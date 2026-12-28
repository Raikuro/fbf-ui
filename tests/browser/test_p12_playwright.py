"""P12 browser tests: SWR optimization page, tables, polling, and errors."""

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
_COMPLETED_JOBS: dict[str, str] = {}

_RATE_004_STATS = (
    "1.9%",
    "85.8%",
    "204,900 EUR",
    "624,500 EUR",
    "1,044,100 EUR",
)
_RATE_003_STATS = (
    "0.0%",
    "95.3%",
    "1,114,700 EUR",
    "2,373,500 EUR",
    "3,632,300 EUR",
)
_CURVE_DATASET_LABELS = [
    "Capital not depleted",
    "Capital preserved",
    "Maximum rate (not depleted)",
    "Maximum rate (preserved)",
    "Target success rate",
]
_CURVE_DEPLETION_DATA = [
    {"x": 3.0, "y": 100.0, "success_count": 2099, "total": 2099},
    {"x": 3.25, "y": 98.8565983802, "success_count": 2075, "total": 2099},
    {"x": 3.5, "y": 98.8565983802, "success_count": 2075, "total": 2099},
    {"x": 3.75, "y": 98.1419723678, "success_count": 2060, "total": 2099},
    {"x": 4.0, "y": 98.1419723678, "success_count": 2060, "total": 2099},
    {"x": 4.25, "y": 98.1419723678, "success_count": 2060, "total": 2099},
    {"x": 4.5, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 4.75, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 5.0, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 5.25, "y": 57.1700809909, "success_count": 1200, "total": 2099},
    {"x": 5.5, "y": 57.1700809909, "success_count": 1200, "total": 2099},
    {"x": 5.75, "y": 57.1700809909, "success_count": 1200, "total": 2099},
    {"x": 6.0, "y": 57.1700809909, "success_count": 1200, "total": 2099},
]
_CURVE_PRESERVATION_DATA = [
    {"x": 3.0, "y": 95.2834683182, "success_count": 2000, "total": 2099},
    {"x": 3.25, "y": 95.2834683182, "success_count": 2000, "total": 2099},
    {"x": 3.5, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 3.75, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 4.0, "y": 85.7551214864, "success_count": 1800, "total": 2099},
    {"x": 4.25, "y": 71.4626012387, "success_count": 1500, "total": 2099},
    {"x": 4.5, "y": 71.4626012387, "success_count": 1500, "total": 2099},
    {"x": 4.75, "y": 71.4626012387, "success_count": 1500, "total": 2099},
    {"x": 5.0, "y": 71.4626012387, "success_count": 1500, "total": 2099},
    {"x": 5.25, "y": 47.6417341591, "success_count": 1000, "total": 2099},
    {"x": 5.5, "y": 47.6417341591, "success_count": 1000, "total": 2099},
    {"x": 5.75, "y": 47.6417341591, "success_count": 1000, "total": 2099},
    {"x": 6.0, "y": 47.6417341591, "success_count": 1000, "total": 2099},
]
_CURVE_MAX_POINTS = [
    {"x": 4.25, "y": 98.1419723678},
    {"x": 3.25, "y": 95.2834683182},
]
_CURVE_TARGET_DATA = [
    {"x": 3.0, "y": 95.0},
    {"x": 6.0, "y": 95.0},
]
_HISTOGRAM_LABELS = [
    "0–0.055M",
    "0.055M–0.11M",
    "0.11M–0.164M",
    "0.164M–0.219M",
    "0.219M–0.274M",
    "0.274M–0.329M",
    "0.329M–0.384M",
    "0.384M–0.439M",
    "0.439M–0.493M",
    "0.493M–0.548M",
    "0.548M–0.603M",
    "0.603M–0.658M",
    "0.658M–0.713M",
    "0.713M–0.768M",
    "0.768M–0.822M",
    "0.822M–0.877M",
    "0.877M–0.932M",
    "0.932M–0.987M",
    "0.987M–1.042M",
    "1.042M–1.097M",
    "≥ 1.097M",
]
_HISTOGRAM_COUNTS = [
    0,
    20,
    109,
    110,
    110,
    109,
    110,
    110,
    109,
    110,
    110,
    109,
    110,
    110,
    109,
    110,
    110,
    109,
    110,
    110,
    105,
]
_HISTOGRAM_SHARES = [
    "0.0%",
    "1.0%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.2%",
    "5.0%",
]


def _fake_build_study_plan(*args: Any, **kwargs: Any) -> Any:
    return SimpleNamespace(plan=SimpleNamespace(units=(object(),)))


def _fake_simulation(
    request: SwrCurveRequest,
    data_dir: str,
    criterion: SwrCriterion,
    rate: Decimal,
) -> _SimulationOutcome:
    mode = Path(data_dir).name
    if mode == "fail":
        raise RuntimeError("simulated optimization failure")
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
    for name in ("dataset", "at_max", "none", "block", "fail"):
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
    _COMPLETED_JOBS.clear()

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
        _COMPLETED_JOBS.clear()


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


def _post_payload(payload: dict[str, str]) -> str:
    request = urllib.request.Request(
        f"{APP_URL}/api/v1/optimize",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        body = json.loads(response.read().decode("utf-8"))
    return str(body["job_id"])


def _post_job(mode: str) -> str:
    return _post_payload(_payload(mode))


def _create_job(mode: str) -> str:
    cached = _COMPLETED_JOBS.get(mode)
    if cached is not None and _SERVICE is not None:
        state = _SERVICE.get_state(cached)
        if state is not None and state.status == ExecutionStatus.COMPLETED:
            return cached
    assert _SERVICE is not None
    job_id = _post_job(mode)
    final = _SERVICE._wait_for_terminal(job_id, timeout=5.0)
    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED, final.error_message
    _COMPLETED_JOBS[mode] = job_id
    return job_id


def _job_id_from_url(page: Page) -> str:
    match = re.search(r"[?&]job=([0-9a-f]+)", page.url)
    assert match is not None, page.url
    return match.group(1)


def _tab_to(page: Page, target_id: str, limit: int = 80) -> None:
    active_id = ""
    for _ in range(limit):
        active_id = str(
            page.evaluate(
                "() => document.activeElement ? (document.activeElement.id || '') : ''"
            )
        )
        if active_id == target_id:
            return
        page.keyboard.press("Tab")
    active_id = str(
        page.evaluate(
            "() => document.activeElement ? (document.activeElement.id || '') : ''"
        )
    )
    assert active_id == target_id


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


def _assert_canvas_visible_with_size(page: Page, selector: str) -> None:
    canvas = page.locator(selector)
    expect(canvas).to_be_visible()
    size = page.evaluate(
        """(selector) => {
            const canvas = document.querySelector(selector);
            if (!canvas) return null;
            const rect = canvas.getBoundingClientRect();
            return {
                width: rect.width,
                height: rect.height,
                pixelWidth: canvas.width,
                pixelHeight: canvas.height
            };
        }""",
        selector,
    )
    assert size is not None
    assert size["width"] > 0
    assert size["height"] > 0
    assert size["pixelWidth"] > 0
    assert size["pixelHeight"] > 0


def _chart_payload(page: Page, selector: str) -> dict[str, Any]:
    result = page.evaluate(
        """(selector) => {
            const canvas = document.querySelector(selector);
            const chart = window.Chart && window.Chart.getChart(canvas);
            if (!chart) return null;
            return {
                labels: Array.isArray(chart.data.labels) ? chart.data.labels : [],
                datasets: (chart.data.datasets || []).map((dataset) => ({
                    label: dataset.label,
                    data: (dataset.data || []).map((item) => {
                        if (item && typeof item === 'object' && !Array.isArray(item)) {
                            const point = { x: item.x, y: item.y };
                            if (item.success_count !== undefined) {
                                point.success_count = item.success_count;
                            }
                            if (item.total !== undefined) {
                                point.total = item.total;
                            }
                            return point;
                        }
                        return item;
                    })
                }))
            };
        }""",
        selector,
    )
    assert isinstance(result, dict)
    return result


def _chart_point_position(
    page: Page, selector: str, dataset_index: int, point_index: int
) -> dict[str, float]:
    position = page.evaluate(
        """({ selector, datasetIndex, pointIndex }) => {
            const canvas = document.querySelector(selector);
            const chart = window.Chart && window.Chart.getChart(canvas);
            if (!chart) return null;
            const point = chart.getDatasetMeta(datasetIndex).data[pointIndex];
            if (!point) return null;
            const rect = canvas.getBoundingClientRect();
            return {
                x: rect.left + point.x,
                y: rect.top + point.y
            };
        }""",
        {
            "selector": selector,
            "datasetIndex": dataset_index,
            "pointIndex": point_index,
        },
    )
    assert isinstance(position, dict)
    return position


def _wait_for_curve_tooltip(page: Page, selector: str) -> None:
    page.wait_for_function(
        """(selector) => {
            const canvas = document.querySelector(selector);
            const chart = window.Chart && window.Chart.getChart(canvas);
            if (!chart || !chart.tooltip) return false;
            const title = chart.tooltip.title || [];
            const body = chart.tooltip.body || [];
            return chart.tooltip.opacity > 0 && title.length > 0 && body.length > 0;
        }""",
        arg=selector,
        timeout=5000,
    )


def _curve_tooltip_text(page: Page, selector: str) -> dict[str, Any]:
    result = page.evaluate(
        """(selector) => {
            const canvas = document.querySelector(selector);
            const chart = window.Chart && window.Chart.getChart(canvas);
            if (!chart || !chart.tooltip) return null;
            const lines = [];
            for (const item of chart.tooltip.body || []) {
                for (const line of item.lines || []) {
                    if (Array.isArray(line)) {
                        lines.push(...line);
                    } else {
                        lines.push(line);
                    }
                }
            }
            return { title: chart.tooltip.title || [], lines };
        }""",
        selector,
    )
    assert isinstance(result, dict)
    return result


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


def _unexpected_console_errors(
    errors: list[str], ignore: tuple[str, ...] = ()
) -> list[str]:
    markers = ("favicon",) + tuple(marker.lower() for marker in ignore)
    return [
        error for error in errors
        if not any(marker in error.lower() for marker in markers)
    ]


def _assert_no_overflow(page: Page) -> None:
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
            bodyWidth: document.body.scrollWidth
        })"""
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1
    assert metrics["bodyWidth"] <= metrics["clientWidth"] + 1


def _described_text(page: Page, locator: Any) -> str:
    described_by = locator.get_attribute("aria-describedby")
    assert described_by
    return str(
        page.evaluate(
            """(ids) => ids.split(/\\s+/).map((id) => {
                const element = document.getElementById(id);
                return element ? element.textContent || '' : '';
            }).join(' ')""",
            described_by,
        )
    )


def _assert_distribution_stats(
    page: Page,
    depletion: str,
    preservation: str,
    p10: str,
    p50: str,
    p90: str,
) -> None:
    expect(page.locator("#swr-depletion-probability")).to_have_text(depletion, timeout=10000)
    expect(page.locator("#swr-preservation-probability")).to_have_text(preservation)
    expect(page.locator("#swr-p10")).to_have_text(p10)
    expect(page.locator("#swr-p50")).to_have_text(p50)
    expect(page.locator("#swr-p90")).to_have_text(p90)


def test_full_run_shows_summary_and_charts(
    page: Page, app_server: SimpleNamespace
) -> None:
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
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
    expect(page.locator("#swr-preservation-value")).to_have_text("3.25%")
    expect(page.locator("#swr-depletion-note")).to_contain_text("98.1%")
    expect(page.locator("#swr-preservation-note")).to_contain_text("95.3%")
    expect(page.locator("#swr-depletion-note")).to_contain_text(
        "Accurate to 0.1 percentage points"
    )
    expect(page.locator("#swr-preservation-note")).to_contain_text(
        "Accurate to 0.1 percentage points"
    )
    expect(page.locator("#swr-result")).to_be_visible()
    expect(page.locator("#swr-rate-select")).to_have_value("0.04")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
    expect(page.locator("#swr-preservation-probability")).to_have_text("85.8%")
    expect(page.locator("#swr-p10")).to_contain_text("EUR")
    expect(page.locator("#swr-p50")).to_contain_text("EUR")
    expect(page.locator("#swr-p90")).to_contain_text("EUR")
    expect(page.locator("#swr-curve-tbody")).to_contain_text("2060 of 2099 cohorts")

    expect(page.locator("#swr-chart-notice")).to_be_hidden()
    expect(page.locator(".swr-chart-container")).to_have_count(2)
    expect(page.locator(".swr-chart-container").nth(0)).to_be_visible()
    expect(page.locator(".swr-chart-container").nth(1)).to_be_visible()
    details_open = page.evaluate(
        "() => Array.from(document.querySelectorAll('details')).map((d) => d.open)"
    )
    assert details_open == [False, False]
    expect(page.locator("#swr-curve-table")).to_be_hidden()
    expect(page.locator("#swr-histogram-table")).to_be_hidden()

    _assert_canvas_visible_with_size(page, "#swr-curve-chart")
    _assert_canvas_visible_with_size(page, "#swr-histogram-chart")
    _wait_for_nonblank_canvas(page, "#swr-curve-chart")
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    assert _canvas_is_nonblank(page, "#swr-curve-chart")
    assert _canvas_is_nonblank(page, "#swr-histogram-chart")

    curve = _chart_payload(page, "#swr-curve-chart")
    assert [dataset["label"] for dataset in curve["datasets"]] == (
        _CURVE_DATASET_LABELS
    )
    assert curve["datasets"][0]["data"] == _CURVE_DEPLETION_DATA
    assert curve["datasets"][1]["data"] == _CURVE_PRESERVATION_DATA
    assert curve["datasets"][2]["data"] == [_CURVE_MAX_POINTS[0]]
    assert curve["datasets"][3]["data"] == [_CURVE_MAX_POINTS[1]]
    assert curve["datasets"][4]["data"] == _CURVE_TARGET_DATA

    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )
    expect(page.locator("#swr-curve-table")).to_be_visible()
    expect(page.locator("#swr-histogram-table")).to_be_visible()
    expect(page.locator("#swr-histogram-tbody tr").first).to_be_visible()

    point = _chart_point_position(page, "#swr-curve-chart", 0, 8)
    page.mouse.click(point["x"], point["y"])
    expect(page.locator("#swr-rate-select")).to_have_value("0.05")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "14.2%", timeout=10000
    )

    page.mouse.move(point["x"] - 20, point["y"] - 20)
    page.mouse.move(point["x"], point["y"])
    _wait_for_curve_tooltip(page, "#swr-curve-chart")
    tooltip = _curve_tooltip_text(page, "#swr-curve-chart")
    assert any("5.00%" in title for title in tooltip["title"])
    row = (
        page.locator("#swr-curve-tbody tr")
        .filter(has_text="5.00%")
        .filter(has_text="Capital not depleted")
    )
    expect(row).to_have_count(1)
    cells = row.locator("td").all_inner_texts()
    assert cells[0] == "5.00%"
    assert cells[3] == "1800 of 2099 cohorts"
    assert f"Capital not depleted: {cells[2]} success" in tooltip["lines"]
    assert "1800 of 2099 cohorts" in tooltip["lines"]
    assert _unexpected_console_errors(errors) == []


def test_histogram_labels_counts_and_shares(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-rate-select")).to_have_value("0.04", timeout=10000)
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )

    histogram = _chart_payload(page, "#swr-histogram-chart")
    assert histogram["labels"] == _HISTOGRAM_LABELS
    assert len(histogram["datasets"]) == 1
    assert histogram["datasets"][0]["label"] == "Cohorts"
    assert histogram["datasets"][0]["data"] == _HISTOGRAM_COUNTS

    rows = page.locator("#swr-histogram-tbody tr")
    assert rows.count() == len(_HISTOGRAM_LABELS)
    cells = [
        [cell.strip() for cell in row.locator("td").all_inner_texts()]
        for row in rows.all()
    ]
    expected_rows = [
        [label, str(count), share]
        for label, count, share in zip(
            _HISTOGRAM_LABELS,
            _HISTOGRAM_COUNTS,
            _HISTOGRAM_SHARES,
            strict=True,
        )
    ]
    assert cells == expected_rows


def test_changing_rate_updates_histogram(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
    select = page.locator("#swr-rate-select")
    expect(select).to_have_value("0.04")
    expect(page.locator("#swr-depletion-probability")).to_have_text("1.9%", timeout=10000)
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )
    before_table = page.locator("#swr-histogram-tbody").inner_text().strip()
    assert before_table
    before_chart = _chart_payload(page, "#swr-histogram-chart")
    assert before_chart["datasets"][0]["data"]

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
    page.wait_for_function(
        """(previous) => {
            const canvas = document.querySelector('#swr-histogram-chart');
            const chart = window.Chart && window.Chart.getChart(canvas);
            return chart &&
                JSON.stringify(chart.data.datasets[0].data) !== previous;
        }""",
        arg=json.dumps(before_chart["datasets"][0]["data"], separators=(",", ":")),
        timeout=10000,
    )
    after_chart = _chart_payload(page, "#swr-histogram-chart")
    assert after_chart["datasets"][0]["data"] != before_chart["datasets"][0]["data"]
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")


def test_distribution_values_at_two_rates(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-rate-select")).to_have_value("0.04")
    _assert_distribution_stats(page, *_RATE_004_STATS)

    page.locator("#swr-rate-select").select_option("0.03")
    expect(page.locator("#swr-rate-select")).to_have_value("0.03")
    _assert_distribution_stats(page, *_RATE_003_STATS)


def test_rate_labels_distinguish_small_differences(
    page: Page, app_server: SimpleNamespace
) -> None:
    payload = _payload("dataset")
    payload.update({
        "rate_min": "0.03001",
        "rate_max": "0.03004",
        "rate_step": "0.0001",
    })
    assert _SERVICE is not None
    job_id = _post_payload(payload)
    final = _SERVICE._wait_for_terminal(job_id, timeout=5.0)
    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED, final.error_message

    page.goto(f"{APP_URL}/optimize?job={job_id}")
    select = page.locator("#swr-rate-select")
    expect(select.locator("option")).to_have_count(2, timeout=10000)
    assert select.locator("option").all_inner_texts() == ["3.001%", "3.004%"]
    expect(page.locator("#swr-curve-tbody")).to_contain_text("3.001%")
    expect(page.locator("#swr-curve-tbody")).to_contain_text("3.004%")


def test_at_range_maximum_summary(
    page: Page, app_server: SimpleNamespace
) -> None:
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


def test_failed_job_shows_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    assert _SERVICE is not None
    job_id = _post_job("fail")
    final = _SERVICE._wait_for_terminal(job_id, timeout=5.0)
    assert final is not None
    assert final.status == ExecutionStatus.FAILED
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text("The optimization failed")
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(page.locator("#swr-progress")).to_be_hidden()
    expect(page.locator("#swr-submit")).to_be_enabled()


def test_422_and_data_dir_errors(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{APP_URL}/optimize")
    alert = page.locator("#swr-alert")
    rate_min = page.locator("#rate-min")
    rate_max = page.locator("#rate-max")
    rate_step = page.locator("#rate-step")
    data_dir = page.locator("#data-dir")

    rate_min.fill("0")
    page.locator("#swr-submit").click()
    expect(alert).to_be_visible()
    expect(alert).to_contain_text("Minimum rate (%): must be at least 0.01")
    expect(rate_min).to_have_attribute("aria-invalid", "true")
    assert "Minimum rate (%): must be at least 0.01" in _described_text(page, rate_min)
    expect(page.locator("#rate-min-error")).to_have_text("must be at least 0.01")
    expect(rate_min).to_be_focused()
    expect(page.locator("#swr-result")).to_be_hidden()

    rate_min.fill("3")
    rate_max.fill("11")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text("Maximum rate (%): must be at most 10")
    expect(rate_max).to_have_attribute("aria-invalid", "true")
    assert "Maximum rate (%): must be at most 10" in _described_text(page, rate_max)
    expect(page.locator("#rate-max-error")).to_have_text("must be at most 10")
    expect(rate_max).to_be_focused()

    rate_max.fill("6")
    rate_step.fill("3.12345")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text("Step rate (%): must have at most 4 decimal places")
    expect(rate_step).to_have_attribute("aria-invalid", "true")
    assert "Step rate (%): must have at most 4 decimal places" in _described_text(
        page, rate_step
    )
    expect(rate_step).to_be_focused()

    rate_step.fill("0.25")
    rate_min.fill("6")
    rate_max.fill("3")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text(
        "Maximum rate (%) must be greater than Minimum rate (%)"
    )
    assert "Value error" not in alert.inner_text()
    for field in (rate_min, rate_max, rate_step):
        expect(field).to_have_attribute("aria-invalid", "true")
        assert "Maximum rate (%) must be greater than Minimum rate (%)" in (
            _described_text(page, field)
        )
    expect(rate_min).to_be_focused()

    rate_min.fill("3")
    rate_max.fill("6")
    rate_min.fill("3")
    data_dir.fill("missing")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text("Dataset directory not found", timeout=10000)
    expect(data_dir).to_have_attribute("aria-invalid", "true")
    assert "Dataset directory" in _described_text(page, data_dir)
    assert "rate_min" not in alert.inner_text()
    assert rate_min.get_attribute("aria-invalid") is None
    expect(data_dir).to_be_focused()
    expect(page.locator("#swr-result")).to_be_hidden()


def test_percent_validation_messages_use_percent_digits(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{APP_URL}/optimize")
    alert = page.locator("#swr-alert")
    equity = page.locator("#equity-allocation")

    equity.fill("1000")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text(
        "Equity allocation (%): must have at most 3 digits before the decimal point"
    )
    expect(equity).to_have_attribute("aria-invalid", "true")
    assert (
        "must have at most 3 digits before the decimal point"
        in _described_text(page, equity)
    )

    equity.fill("0.000001")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text(
        "Equity allocation (%): must have at most 5 digits"
    )
    expect(equity).to_have_attribute("aria-invalid", "true")
    assert "must have at most 5 digits" in _described_text(page, equity)


def test_client_side_number_message(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{APP_URL}/optimize")
    posted: list[str] = []

    def _on_request(request: Any) -> None:
        if request.method == "POST" and request.url.endswith("/api/v1/optimize"):
            posted.append(request.url)

    page.on("request", _on_request)
    rate_min = page.locator("#rate-min")
    submit = page.locator("#swr-submit")

    rate_min.fill("1e99999999")
    submit.click()
    expect(page.locator("#rate-min-error")).to_have_text(
        "Enter a number, for example 3.25"
    )
    expect(rate_min).to_have_attribute("aria-invalid", "true")
    assert "Enter a number, for example 3.25" in _described_text(page, rate_min)
    expect(rate_min).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []

    rate_min.fill("3")
    horizon = page.locator("#horizon-years")
    horizon.fill("30.5")
    submit.click()
    expect(page.locator("#horizon-years-error")).to_contain_text("whole number")
    expect(horizon).to_have_attribute("aria-invalid", "true")
    expect(horizon).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []

    horizon.fill("30")
    rate_max = page.locator("#rate-max")
    rate_max.fill("9" * 33)
    submit.click()
    expect(page.locator("#rate-max-error")).to_have_text(
        "Enter a number, for example 3.25"
    )
    expect(rate_max).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []


def test_exact_json_sent_for_non_trivial_percents(
    page: Page, app_server: SimpleNamespace
) -> None:
    captured: list[dict[str, str]] = []

    def _capture(route: Any) -> None:
        if route.request.method == "POST":
            captured.append(route.request.post_data_json)
            route.fulfill(
                status=422,
                content_type="application/json",
                body=json.dumps({
                    "detail": [{
                        "type": "value_error",
                        "loc": ["body"],
                        "msg": "Value error, rate grid must not exceed 31 points",
                        "input": {},
                        "ctx": {"error": {}},
                    }]
                }),
            )
        else:
            route.continue_()

    page.route(f"{APP_URL}/api/v1/optimize", _capture)
    page.goto(f"{APP_URL}/optimize")
    page.locator("#rate-min").fill("3.125")
    page.locator("#rate-max").fill("100.00005")
    page.locator("#rate-step").fill("3.12345")
    page.locator("#swr-submit").click()
    expect(page.locator("#swr-alert")).to_be_visible()
    assert len(captured) == 1
    assert captured[0] == {
        "data_dir": "",
        "equity_allocation": "1.00",
        "horizon_years": "30",
        "initial_wealth": "1000000",
        "target_success_rate": "0.95",
        "rate_min": "0.03125",
        "rate_max": "1.0000005",
        "rate_step": "0.0312345",
    }


def test_page_with_cdn_blocked(page: Page, app_server: SimpleNamespace) -> None:
    cdn_requests: list[str] = []

    def _block_cdn(route: Any) -> None:
        cdn_requests.append(route.request.url)
        route.abort()

    page.route("**cdn.jsdelivr.net**", _block_cdn)
    errors = _track_console_errors(page)
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
    expect(page.locator("#swr-depletion-probability")).to_have_text("1.9%", timeout=10000)
    expect(page.locator("#swr-chart-notice")).to_have_text(
        "Chart.js could not be loaded. The summary and data tables are still "
        "available without the charts."
    )
    expect(page.locator(".swr-chart-container")).to_have_count(2)
    expect(page.locator(".swr-chart-container").nth(0)).to_be_hidden()
    expect(page.locator(".swr-chart-container").nth(1)).to_be_hidden()
    expect(page.locator("#swr-curve-chart")).to_be_hidden()
    expect(page.locator("#swr-histogram-chart")).to_be_hidden()
    expect(page.locator("#swr-curve-table")).to_be_visible()
    expect(page.locator("#swr-histogram-table")).to_be_visible()
    details_open = page.evaluate(
        "() => Array.from(document.querySelectorAll('details')).map((d) => d.open)"
    )
    assert details_open == [True, True]
    assert len(cdn_requests) == 1
    assert "chart.js@4.4.7" in cdn_requests[0]
    assert _unexpected_console_errors(errors, ("net::err_failed",)) == []


def test_failed_distribution_then_good(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    errors = _track_console_errors(page)
    state = {"failed": False}

    def _fail_once(route: Any) -> None:
        if not state["failed"]:
            state["failed"] = True
            route.fulfill(
                status=500,
                content_type="application/json",
                body=json.dumps({
                    "detail": {
                        "error": {
                            "code": "INTERNAL",
                            "message": "Distribution unavailable.",
                        }
                    }
                }),
            )
        else:
            route.continue_()

    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-rate-select")).to_have_value("0.04")
    _assert_distribution_stats(page, *_RATE_004_STATS)
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )

    distribution_pattern = re.compile(r"/api/v1/optimize/[0-9a-f]+/distribution\?")
    page.route(distribution_pattern, _fail_once)
    page.locator("#swr-rate-select").select_option("0.03")
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text("Distribution unavailable.")
    expect(page.locator("#swr-depletion-probability")).to_have_text("—")
    expect(page.locator("#swr-preservation-probability")).to_have_text("—")
    expect(page.locator("#swr-p10")).to_have_text("—")
    expect(page.locator("#swr-p50")).to_have_text("—")
    expect(page.locator("#swr-p90")).to_have_text("—")
    expect(page.locator("#swr-histogram-tbody tr")).to_have_count(0)

    page.locator("#swr-rate-select").select_option("0.0325")
    expect(alert).to_be_hidden(timeout=10000)
    expect(page.locator("#swr-depletion-probability")).to_have_text("1.1%")
    expect(page.locator("#swr-preservation-probability")).to_have_text("95.3%")
    expect(page.locator("#swr-histogram-tbody tr").first).to_be_visible()
    assert _unexpected_console_errors(errors, ("status of 500",)) == []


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


def test_cancel_409_polls_final_state(
    page: Page, app_server: SimpleNamespace
) -> None:
    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    errors = _track_console_errors(page)
    try:
        page.goto(f"{APP_URL}/optimize")
        page.locator("#data-dir").fill("block")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        job_id = _job_id_from_url(page)
        handled: list[str] = []

        def _cancel_409(route: Any) -> None:
            _RELEASE_BLOCKING.set()
            assert _SERVICE is not None
            final = _SERVICE._wait_for_terminal(job_id, timeout=5.0)
            assert final is not None
            assert final.status == ExecutionStatus.COMPLETED
            handled.append(job_id)
            route.fulfill(
                status=409,
                content_type="application/json",
                body=json.dumps({
                    "detail": {
                        "error": {
                            "code": "INVALID_STATE",
                            "message": "Job is already in terminal state 'COMPLETED'.",
                        }
                    }
                }),
            )

        cancel_pattern = re.compile(
            rf"/api/v1/optimize/{re.escape(job_id)}/cancel$"
        )
        page.route(cancel_pattern, _cancel_409)
        page.locator("#swr-cancel").click()
        expect(page.locator("#swr-alert")).to_be_hidden(timeout=10000)
        expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
        assert handled == [job_id]
        assert _unexpected_console_errors(errors, ("status of 409",)) == []
    finally:
        _RELEASE_BLOCKING.set()


def test_cancel_failure_restores_progress(
    page: Page, app_server: SimpleNamespace
) -> None:
    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    errors = _track_console_errors(page)
    try:
        page.goto(f"{APP_URL}/optimize")
        page.locator("#data-dir").fill("block")
        page.locator("#swr-submit").click()
        progress_text = page.locator("#swr-progress-text")
        expect(progress_text).to_contain_text("Simulating rates:", timeout=10000)
        before_text = progress_text.inner_text()
        job_id = _job_id_from_url(page)
        cancel_pattern = re.compile(
            rf"/api/v1/optimize/{re.escape(job_id)}/cancel$"
        )
        calls = {"count": 0}

        def _fail_cancel(route: Any) -> None:
            calls["count"] += 1
            if calls["count"] == 1:
                route.abort("failed")
            else:
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"detail": "Temporary cancel failure."}),
                )

        page.route(cancel_pattern, _fail_cancel)
        cancel_button = page.locator("#swr-cancel")
        cancel_button.click()
        expect(page.locator("#swr-alert")).to_contain_text(
            "Could not cancel the job", timeout=5000
        )
        expect(progress_text).to_have_text(before_text, timeout=5000)
        expect(cancel_button).to_be_enabled()

        cancel_button.click()
        expect(page.locator("#swr-alert")).to_contain_text(
            "Temporary cancel failure.", timeout=5000
        )
        expect(progress_text).to_have_text(before_text, timeout=5000)
        expect(cancel_button).to_be_enabled()
        assert _unexpected_console_errors(
            errors, ("net::err_failed", "status of 503")
        ) == []
    finally:
        _RELEASE_BLOCKING.set()


def test_keyboard_cancel_and_rate_selector(
    page: Page, app_server: SimpleNamespace
) -> None:
    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    try:
        page.goto(f"{APP_URL}/optimize")
        page.locator("#data-dir").fill("block")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        _tab_to(page, "swr-cancel")
        page.keyboard.press("Enter")
        expect(page.locator("#swr-progress-text")).to_have_text("Cancelling…", timeout=5000)
        _RELEASE_BLOCKING.set()
        expect(page.locator("#swr-progress-text")).to_have_text("Cancelled", timeout=10000)
    finally:
        _RELEASE_BLOCKING.set()

    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-rate-select")).to_have_value("0.04", timeout=10000)
    _tab_to(page, "swr-rate-select")
    page.keyboard.press("Home")
    expect(page.locator("#swr-rate-select")).to_have_value("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text("0.0%", timeout=10000)


def test_reload_resumes_from_url_and_active_polling(
    page: Page, app_server: SimpleNamespace
) -> None:
    job_id = _create_job("dataset")
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
    assert f"job={job_id}" in page.url

    page.reload()
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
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
        expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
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
    _tab_to(page, "data-dir")
    page.keyboard.type("missing")
    _tab_to(page, "swr-submit")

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
        expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
        _wait_for_nonblank_canvas(page, "#swr-curve-chart")
        _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
        page.evaluate(
            """() => {
                document.querySelectorAll('details').forEach((details) => {
                    details.open = true;
                });
            }"""
        )
        _assert_no_overflow(page)

        page.set_viewport_size({"width": 1920, "height": 1080})
        page.wait_for_function(
            """() => {
                const canvas = document.querySelector('#swr-curve-chart');
                return canvas && canvas.getBoundingClientRect().width > 500;
            }""",
            timeout=10000,
        )
        _assert_no_overflow(page)
    finally:
        page.set_viewport_size({"width": 1920, "height": 1080})


def test_no_horizontal_overflow_with_errors_and_progress(
    page: Page, app_server: SimpleNamespace
) -> None:
    _RELEASE_BLOCKING.clear()
    _BLOCKING_STARTED.clear()
    page.set_viewport_size({"width": 375, "height": 800})
    try:
        page.goto(f"{APP_URL}/optimize")
        page.locator("#rate-min").fill("0")
        page.locator("#rate-max").fill("11")
        page.locator("#rate-step").fill("3.12345")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-alert")).to_be_visible()
        expect(page.locator("#rate-min-error")).to_be_visible()
        _assert_no_overflow(page)

        page.locator("#data-dir").fill("block")
        page.locator("#rate-min").fill("3")
        page.locator("#rate-max").fill("6")
        page.locator("#rate-step").fill("0.25")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        expect(page.locator("#swr-cancel")).to_be_visible()
        _assert_no_overflow(page)
    finally:
        _RELEASE_BLOCKING.set()
        page.set_viewport_size({"width": 1920, "height": 1080})


def test_no_console_errors(page: Page, app_server: SimpleNamespace) -> None:
    job_id = _create_job("dataset")
    errors = _track_console_errors(page)
    page.goto(f"{APP_URL}/optimize?job={job_id}")
    expect(page.locator("#swr-depletion-value")).to_have_text("4.25%", timeout=10000)
    _wait_for_nonblank_canvas(page, "#swr-curve-chart")
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    page.locator("#swr-rate-select").select_option("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text("0.0%", timeout=10000)
    assert _unexpected_console_errors(errors) == []
