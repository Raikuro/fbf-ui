"""P12 browser tests: SWR optimization page, charts, polling, and errors."""

from __future__ import annotations

import contextlib
import json
import re
import socket
import threading
import urllib.request
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright

import fbf.ui.api.optimize as optimize_api
import fbf.ui.main as ui_main
from fbf.ui.main import create_app
from fbf.ui.orchestration import optimization_service as opt
from fbf.ui.orchestration.execution_service import ExecutionStatus
from fbf.ui.orchestration.optimization_service import (
    OptimizationService,
    SwrCriterion,
    SwrCurveRequest,
    _SimulationOutcome,
)
from fbf.ui.orchestration.study_service import StudyService

APP_HOST = "127.0.0.1"
APP_URL = ""
_SERVICE: OptimizationService | None = None
_BLOCKING_STARTED = threading.Event()
_RELEASE_BLOCKING = threading.Event()
_SIM_CACHE: dict[tuple[str, str, str], _SimulationOutcome] = {}


def _fake_build_study_plan(*args: Any, **kwargs: Any) -> Any:
    return SimpleNamespace(plan=SimpleNamespace(units=(object(),)))


def _fake_simulation(
    request: SwrCurveRequest,
    data_dir: str,
    criterion: SwrCriterion,
    rate: Decimal,
) -> _SimulationOutcome:
    mode = Path(data_dir).name
    if mode == "block":
        _BLOCKING_STARTED.set()
        if not _RELEASE_BLOCKING.wait(timeout=10.0):
            raise RuntimeError("blocking fake timed out")
    key = (mode, criterion.value, str(rate))
    cached = _SIM_CACHE.get(key)
    if cached is not None:
        return cached

    total = 2099
    if mode == "at_max":
        success_count = 2000
    elif mode == "none":
        success_count = 100
    elif criterion is SwrCriterion.DEPLETION:
        if rate < Decimal("0.0325"):
            success_count = 2099
        elif rate < Decimal("0.0375"):
            success_count = 2075
        elif rate <= Decimal("0.043"):
            success_count = 2060
        elif rate <= Decimal("0.05"):
            success_count = 1800
        else:
            success_count = 1200
    else:
        if rate <= Decimal("0.0325"):
            success_count = 2000
        elif rate <= Decimal("0.04"):
            success_count = 1800
        elif rate <= Decimal("0.05"):
            success_count = 1500
        else:
            success_count = 1000

    if criterion is SwrCriterion.DEPLETION:
        if rate == Decimal("0.04"):
            base = Decimal("100000")
            step = Decimal("500")
        else:
            base = Decimal("500000") + rate * Decimal("10000000")
            step = Decimal("1500")
        terminal_wealth = tuple(base + step * index for index in range(total))
    else:
        terminal_wealth = (Decimal("500000"),)

    outcome = _SimulationOutcome(
        success_count=success_count,
        total_cohorts=total,
        terminal_wealth=terminal_wealth,
    )
    _SIM_CACHE[key] = outcome
    return outcome


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((APP_HOST, 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def app_server(tmp_path_factory: pytest.TempPathFactory) -> Generator[SimpleNamespace]:
    global APP_URL, _SERVICE

    root = tmp_path_factory.mktemp("p12_data")
    for name in ("dataset", "at_max", "none", "block"):
        (root / name).mkdir()

    monkeypatch = pytest.MonkeyPatch()
    service = OptimizationService(max_workers=1)
    service_was_patched = False
    thread: threading.Thread | None = None
    server: uvicorn.Server | None = None

    monkeypatch.setattr(opt, "build_study_plan", _fake_build_study_plan)
    monkeypatch.setattr(opt, "_run_simulation", _fake_simulation)
    monkeypatch.setattr(optimize_api, "_service", service)
    monkeypatch.setattr(ui_main, "_optimization_service", service)
    service_was_patched = True
    monkeypatch.setattr(
        optimize_api,
        "_study_service",
        StudyService(workspace_root=root),
    )
    _SERVICE = service

    port = _free_port()
    APP_URL = f"http://{APP_HOST}:{port}"
    app = create_app()
    config = uvicorn.Config(
        app,
        host=APP_HOST,
        port=port,
        log_level="error",
        access_log=False,
    )
    server = uvicorn.Server(config)

    def _run_server() -> None:
        with contextlib.suppress(Exception):
            server.run()

    try:
        thread = threading.Thread(target=_run_server, daemon=True)
        thread.start()

        for _ in range(60):
            try:
                urllib.request.urlopen(f"{APP_URL}/api/v1/health", timeout=1)
                break
            except Exception:
                threading.Event().wait(0.25)
        else:
            pytest.fail("Server failed to start within 15 seconds")

        yield SimpleNamespace(
            url=APP_URL,
            service=service,
            root=root,
            server=server,
            thread=thread,
        )
    finally:
        _RELEASE_BLOCKING.set()
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5)
        if service_was_patched:
            with contextlib.suppress(Exception):
                service.shutdown(wait=True)
        monkeypatch.undo()
        _SERVICE = None


@pytest.fixture(scope="module")
def browser(app_server: SimpleNamespace) -> Generator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(headless=True)
        yield launched
        launched.close()


@pytest.fixture(scope="module")
def browser_context(browser: Browser) -> Generator[BrowserContext]:
    context = browser.new_context(viewport={"width": 1920, "height": 1080})
    yield context
    context.close()


@pytest.fixture
def page(browser_context: BrowserContext) -> Generator[Page]:
    new_page = browser_context.new_page()
    yield new_page
    new_page.close()


def _payload(data_dir: str) -> dict[str, str]:
    return {
        "data_dir": data_dir,
        "equity_allocation": "1",
        "horizon_years": "30",
        "initial_wealth": "1000000",
        "target_success_rate": "0.95",
        "rate_min": "0.03",
        "rate_max": "0.06",
        "rate_step": "0.0025",
    }


def _post_job(mode: str) -> str:
    request = urllib.request.Request(
        f"{APP_URL}/api/v1/optimize",
        data=json.dumps(_payload(mode)).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        body = json.loads(response.read().decode("utf-8"))
    return str(body["job_id"])


def _create_job(mode: str) -> str:
    assert _SERVICE is not None
    job_id = _post_job(mode)
    final = _SERVICE._wait_for_terminal(job_id, timeout=5.0)
    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED, final.error_message
    return job_id


def _wait_for_nonblank_canvas(page: Page, selector: str) -> None:
    page.wait_for_function(
        """(selector) => {
            const canvas = document.querySelector(selector);
            if (!canvas || !canvas.width || !canvas.height) return false;
            const context = canvas.getContext('2d');
            if (!context) return false;
            const data = context.getImageData(0, 0, canvas.width, canvas.height).data;
            for (let index = 3; index < data.length; index += 4) {
                if (data[index] !== 0) return true;
            }
            return false;
        }""",
        arg=selector,
        timeout=10000,
    )


def _canvas_is_nonblank(page: Page, selector: str) -> bool:
    result = page.evaluate(
        """(selector) => {
            const canvas = document.querySelector(selector);
            if (!canvas || !canvas.width || !canvas.height) return false;
            const context = canvas.getContext('2d');
            if (!context) return false;
            const data = context.getImageData(0, 0, canvas.width, canvas.height).data;
            for (let index = 3; index < data.length; index += 4) {
                if (data[index] !== 0) return true;
            }
            return false;
        }""",
        selector,
    )
    return bool(result)


def _track_console_errors(page: Page) -> list[str]:
    errors: list[str] = []

    def _on_console(message: Any) -> None:
        if message.type == "error":
            errors.append(str(message.text))

    def _on_page_error(error: Any) -> None:
        errors.append(str(error))

    page.on("console", _on_console)
    page.on("pageerror", _on_page_error)
    return errors


def _unexpected_console_errors(errors: list[str]) -> list[str]:
    ignored = ("favicon", "failed to load resource", "net::err")
    return [
        error for error in errors
        if not any(marker in error.lower() for marker in ignored)
    ]


def test_full_run_shows_summary_and_charts(page: Page, app_server: SimpleNamespace) -> None:
    errors = _track_console_errors(page)
    page.goto(f"{APP_URL}/optimize")
    empty = page.locator("#swr-empty")
    expect(empty).to_be_visible()
    expect(empty).to_contain_text("Capital not depleted")
    expect(empty).to_contain_text("Capital preserved")
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(page.locator("#data-dir")).to_have_value("")
    expect(page.locator("#equity-allocation")).to_have_value("100")
    expect(page.locator("#rate-step")).to_have_value("0.25")

    page.locator("#data-dir").fill("dataset")
    page.locator("#swr-submit").click()

    expect(page).to_have_url(re.compile(r"\?job=[0-9a-f]+"))
    expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    expect(page.locator("#swr-preservation-value")).to_have_text("3.18%")
    expect(page.locator("#swr-depletion-note")).to_contain_text("98.1%")
    expect(page.locator("#swr-preservation-note")).to_contain_text("95.3%")
    expect(page.locator("#swr-result")).to_be_visible()
    expect(page.locator("#swr-rate-select")).to_have_value("0.04")
    expect(page.locator("#swr-depletion-probability")).to_have_text("1.9%", timeout=10000)
    expect(page.locator("#swr-preservation-probability")).to_have_text("85.8%")
    expect(page.locator("#swr-p10")).to_contain_text("EUR")
    expect(page.locator("#swr-p50")).to_contain_text("EUR")
    expect(page.locator("#swr-p90")).to_contain_text("EUR")
    expect(page.locator("#swr-curve-tbody")).to_contain_text("2060 of 2099 cohorts")
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )
    expect(page.locator("#swr-histogram-tbody tr").first).to_be_visible()

    _wait_for_nonblank_canvas(page, "#swr-curve-chart")
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    assert _canvas_is_nonblank(page, "#swr-curve-chart")
    assert _canvas_is_nonblank(page, "#swr-histogram-chart")
    assert _unexpected_console_errors(errors) == []


def test_changing_rate_updates_histogram(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    select = page.locator("#swr-rate-select")
    expect(select).to_have_value("0.04")
    expect(page.locator("#swr-depletion-probability")).to_have_text("1.9%", timeout=10000)
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )
    before_table = page.locator("#swr-histogram-tbody").inner_text().strip()
    assert before_table

    select.select_option("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text("0.0%", timeout=10000)
    page.wait_for_function(
        """(previous) => {
            const body = document.querySelector('#swr-histogram-tbody');
            return body && body.innerText.trim() !== previous;
        }""",
        arg=before_table,
        timeout=10000,
    )
    assert page.locator("#swr-histogram-tbody").inner_text().strip() != before_table
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")


def test_at_range_maximum_summary(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("at_max")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expected = "At least 6.00% (range maximum)"
    expect(page.locator("#swr-depletion-value")).to_have_text(expected, timeout=10000)
    expect(page.locator("#swr-preservation-value")).to_have_text(expected)
    expect(page.locator("#swr-depletion-note")).to_contain_text("95.3%")


def test_none_summary(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("none")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expected = "No rate in the range reaches 95%"
    expect(page.locator("#swr-depletion-value")).to_have_text(expected, timeout=10000)
    expect(page.locator("#swr-preservation-value")).to_have_text(expected)


def test_422_and_data_dir_errors(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{APP_URL}/optimize")
    alert = page.locator("#swr-alert")
    rate_min = page.locator("#rate-min")

    rate_min.fill("0")
    page.locator("#swr-submit").click()
    expect(alert).to_be_visible()
    expect(alert).to_contain_text("rate_min")
    expect(alert).to_contain_text("Input should")
    expect(rate_min).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#swr-result")).to_be_hidden()

    rate_min.fill("3")
    page.locator("#data-dir").fill("missing")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text("Dataset directory not found", timeout=10000)
    assert "rate_min" not in alert.inner_text()
    assert rate_min.get_attribute("aria-invalid") is None
    expect(page.locator("#swr-result")).to_be_hidden()


def test_cancel_while_fake_blocks(page: Page, app_server: SimpleNamespace) -> None:
    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    try:
        page.goto(f"{APP_URL}/optimize")
        page.locator("#data-dir").fill("block")
        page.locator("#swr-submit").click()

        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        cancel_button = page.locator("#swr-cancel")
        expect(cancel_button).to_be_visible()
        cancel_button.click()

        expect(page.locator("#swr-progress-text")).to_have_text("Cancelling…", timeout=5000)
        _RELEASE_BLOCKING.set()
        expect(page.locator("#swr-progress-text")).to_have_text("Cancelled", timeout=10000)
        expect(page.locator("#swr-result")).to_be_hidden()
        expect(cancel_button).to_be_hidden()
    finally:
        _RELEASE_BLOCKING.set()


def test_reload_resumes_from_url_and_active_polling(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    assert f"job={job_id}" in page.url

    page.reload()
    expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    expect(page.locator("#swr-result")).to_be_visible()

    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    active_job_id = _post_job("block")
    assert _BLOCKING_STARTED.wait(timeout=2.0)
    try:
        page.goto(f"{APP_URL}/optimize?job={active_job_id}")
        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        _RELEASE_BLOCKING.set()
        expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    finally:
        _RELEASE_BLOCKING.set()


def test_unknown_job_message(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{APP_URL}/optimize?job=does-not-exist")
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text(
        "Results are kept in memory only until the server restarts."
    )
    expect(page.locator("#swr-result")).to_be_hidden()


def test_keyboard_only_submit(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{APP_URL}/optimize")
    active_id = ""
    for _ in range(40):
        active_id = str(
            page.evaluate(
                "() => document.activeElement ? (document.activeElement.id || '') : ''"
            )
        )
        if active_id == "data-dir":
            break
        page.keyboard.press("Tab")
    assert active_id == "data-dir"

    page.keyboard.type("missing")
    submit_focused = False
    for _ in range(40):
        active_id = str(
            page.evaluate(
                "() => document.activeElement ? (document.activeElement.id || '') : ''"
            )
        )
        if active_id == "swr-submit":
            submit_focused = True
            break
        page.keyboard.press("Tab")
    assert submit_focused

    focus_style = page.evaluate(
        """() => {
            const element = document.activeElement;
            const style = getComputedStyle(element);
            return {
                outlineStyle: style.outlineStyle,
                outlineWidth: style.outlineWidth
            };
        }"""
    )
    assert focus_style["outlineStyle"] != "none"
    assert focus_style["outlineWidth"] != "0px"

    page.keyboard.press("Enter")
    expect(page.locator("#swr-alert")).to_contain_text(
        "Dataset directory not found", timeout=10000
    )


def test_no_horizontal_overflow(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("dataset")
    page.set_viewport_size({"width": 375, "height": 800})
    try:
        page.goto(f"{APP_URL}/optimize?job={job_id}")
        expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
        _wait_for_nonblank_canvas(page, "#swr-curve-chart")
        _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
        page.evaluate(
            """() => {
                document.querySelectorAll('details').forEach((details) => {
                    details.open = true;
                });
            }"""
        )
        metrics_small = page.evaluate(
            """() => ({
                scrollWidth: document.documentElement.scrollWidth,
                clientWidth: document.documentElement.clientWidth,
                bodyWidth: document.body.scrollWidth
            })"""
        )
        assert metrics_small["scrollWidth"] <= metrics_small["clientWidth"] + 1
        assert metrics_small["bodyWidth"] <= metrics_small["clientWidth"] + 1

        page.set_viewport_size({"width": 1920, "height": 1080})
        page.wait_for_function(
            """() => {
                const canvas = document.querySelector('#swr-curve-chart');
                return canvas && canvas.getBoundingClientRect().width > 500;
            }""",
            timeout=10000,
        )
        metrics_large = page.evaluate(
            """() => ({
                scrollWidth: document.documentElement.scrollWidth,
                clientWidth: document.documentElement.clientWidth,
                bodyWidth: document.body.scrollWidth
            })"""
        )
        assert metrics_large["scrollWidth"] <= metrics_large["clientWidth"] + 1
        assert metrics_large["bodyWidth"] <= metrics_large["clientWidth"] + 1
    finally:
        page.set_viewport_size({"width": 1920, "height": 1080})


def test_no_console_errors(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("dataset")
    errors = _track_console_errors(page)
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.21%", timeout=10000)
    _wait_for_nonblank_canvas(page, "#swr-curve-chart")
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    page.locator("#swr-rate-select").select_option("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text("0.0%", timeout=10000)
    assert _unexpected_console_errors(errors) == []
