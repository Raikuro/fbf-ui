"""Playwright browser tests for the SWR optimization page."""

from __future__ import annotations

import contextlib
import json
import re
import socket
import threading
import urllib.request
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from support import UUID, FakeService, run_answer

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

APP_HOST = "127.0.0.1"
MISSING_RUN_ID = "99999999-9999-4999-8999-999999999999"
SIMULATIONS = 2099
TARGETS = (
    "0.4",
    "0.40",
    "0.5",
    "0.50",
    "0.9",
    "0.90",
    "0.95",
    "0.98",
    "0.99",
)

# The outcomes of the two rates that the tests look at.
_RATE_0043_STATS = ("1.9%", "85.8%", "204,900 EUR", "624,500 EUR", "1,044,100 EUR")
_RATE_003_STATS = ("0.0%", "95.3%", "264,900 EUR", "684,500 EUR", "1,104,100 EUR")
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

_DEPLETION_COUNTS: dict[int, int] = {}
_PRESERVATION_COUNTS: dict[int, int] = {}
for _rate_index in range(101):
    if _rate_index <= 30:
        _DEPLETION_COUNTS[_rate_index] = SIMULATIONS
    elif _rate_index <= 36:
        _DEPLETION_COUNTS[_rate_index] = 2075
    elif _rate_index <= 43:
        _DEPLETION_COUNTS[_rate_index] = 2060
    elif _rate_index <= 50:
        _DEPLETION_COUNTS[_rate_index] = 1800
    else:
        _DEPLETION_COUNTS[_rate_index] = 1200

    if _rate_index <= 32:
        _PRESERVATION_COUNTS[_rate_index] = 2000
    elif _rate_index <= 43:
        _PRESERVATION_COUNTS[_rate_index] = 1800
    elif _rate_index <= 50:
        _PRESERVATION_COUNTS[_rate_index] = 1500
    else:
        _PRESERVATION_COUNTS[_rate_index] = 1000


def _rate_string(index: int) -> str:
    return f"{index / 1000:.3f}".rstrip("0").rstrip(".") or "0"


def _configurations() -> list[dict[str, Any]]:
    configurations: list[dict[str, Any]] = []
    for rate_index in range(101):
        withdrawal_rate = _rate_string(rate_index)
        for target_flag, counts in (
            (0, _DEPLETION_COUNTS),
            (1, _PRESERVATION_COUNTS),
        ):
            configurations.append(
                {
                    "configuration_index": rate_index * 2 + target_flag,
                    "parameters": {
                        "equity_allocation": "1",
                        "horizon_years": "30",
                        "withdrawal_rate": withdrawal_rate,
                        "final_value_target": str(target_flag),
                    },
                    "simulations": SIMULATIONS,
                    "successes": counts[rate_index],
                    "lowest_final_wealth": "100000",
                    "median_final_wealth": "200000",
                    "highest_final_wealth": "300000",
                    "mean_final_wealth": "200000",
                    "worst_drawdown": 0.35,
                    "mean_max_drawdown": 0.2,
                    "currency": "EUR",
                }
            )
    return configurations


CONFIGURATIONS = _configurations()


def _completed_run(**changes: Any) -> dict[str, Any]:
    return run_answer(
        state="completed",
        batches_completed=8,
        started_at="2026-12-29T10:00:01+00:00",
        finished_at="2026-12-29T10:01:00+00:00",
    ) | changes


def _running_run(**changes: Any) -> dict[str, Any]:
    return run_answer(
        state="running",
        batches_completed=4,
        started_at="2026-12-29T10:00:01+00:00",
    ) | changes


def _highest_rates(target_text: str) -> dict[str, Any]:
    from decimal import Decimal

    target = Decimal(target_text)
    rates: list[dict[str, Any]] = []
    for flag, counts in ((0, _DEPLETION_COUNTS), (1, _PRESERVATION_COUNTS)):
        best_index: int | None = None
        for rate_index in range(101):
            if Decimal(counts[rate_index]) / Decimal(SIMULATIONS) >= target:
                best_index = rate_index
        if best_index is None:
            rates.append(
                {
                    "parameters": {"final_value_target": str(flag)},
                    "withdrawal_rate": None,
                    "next_rate": None,
                    "configuration_index": None,
                    "simulations": 0,
                    "successes": None,
                }
            )
            continue
        next_rate = (
            _rate_string(best_index + 1) if best_index < 100 else None
        )
        rates.append(
            {
                "parameters": {"final_value_target": str(flag)},
                "withdrawal_rate": _rate_string(best_index),
                "next_rate": next_rate,
                "configuration_index": best_index * 2 + flag,
                "simulations": SIMULATIONS,
                "successes": counts[best_index],
            }
        )
    return {"target": target_text, "rates": rates}


HIGHEST_RATES = {target: _highest_rates(target) for target in TARGETS}


def _outcomes(configuration_index: int) -> dict[str, Any]:
    base = 100_000 if configuration_index == 86 else 100_000 + configuration_index * 1_000
    return {
        "complete": True,
        "outcomes": [
            {"final_wealth": str(base + item * 500)}
            for item in range(SIMULATIONS)
        ],
        "next": None,
    }


OUTCOMES = {
    index: _outcomes(index)
    for index in (0, 60, 64, 80, 86, 100, 200)
}


def _clear_fake(fake: FakeService) -> None:
    fake.answers.clear()
    fake.query_answers.clear()
    fake.read_studies()
    fake.requests.clear()
    fake.headers.clear()


def _install_complete(fake: FakeService) -> None:
    fake.answer("POST", "/runs", run_answer())
    fake.answer(
        "POST",
        f"/runs/{UUID}/cancel",
        _completed_run(state="cancelled", batches_completed=2),
    )
    fake.answer("GET", f"/runs/{UUID}", _completed_run())
    fake.answer(
        "GET",
        f"/runs/{UUID}/results",
        {
            "complete": True,
            "cohorts": CONFIGURATIONS[0]["simulations"],
            "configurations": CONFIGURATIONS,
        },
    )
    fake.answer("GET", f"/runs/{UUID}/definition", {"initial_wealth": "1000000"})
    for target, answer in HIGHEST_RATES.items():
        fake.answer_query(
            "GET",
            f"/runs/{UUID}/highest-rates",
            {"target": target},
            answer,
        )
    for index, answer in OUTCOMES.items():
        fake.answer_query(
            "GET",
            f"/runs/{UUID}/outcomes",
            {"configuration_index": str(index), "limit": "10000"},
            answer,
        )


def _set_answer(
    fake: FakeService,
    method: str,
    path: str,
    body: Any,
    status: int = 200,
) -> None:
    fake.answers[(method, path)] = [(status, body)]


def _set_query_answer(
    fake: FakeService,
    method: str,
    path: str,
    query: dict[str, str],
    body: Any,
    status: int = 200,
) -> None:
    key = (method, path, tuple(sorted(query.items())))
    fake.query_answers[key] = [(status, body)]


def _fake_requests(
    fake: FakeService, path: str, method: str | None = None
) -> list[Any]:
    return [
        request
        for request in fake.requests
        if request.path == path and (method is None or request.method == method)
    ]


def _fake_queries(
    fake: FakeService, path: str, method: str = "GET"
) -> list[dict[str, str]]:
    return [
        request.query
        for request in fake.requests
        if request.path == path and request.method == method
    ]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((APP_HOST, 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def fake_service() -> Generator[FakeService]:
    fake = FakeService()
    thread = threading.Thread(target=fake.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        fake.shutdown()
        fake.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _fresh_fake(fake_service: FakeService) -> None:
    _clear_fake(fake_service)
    _install_complete(fake_service)


@pytest.fixture(scope="module")
def app_server(fake_service: FakeService) -> Generator[SimpleNamespace]:
    port = _free_port()
    url = f"http://{APP_HOST}:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(Settings(api_url=fake_service.url)),
            host=APP_HOST,
            port=port,
            log_level="error",
            access_log=False,
        )
    )

    def _run() -> None:
        with contextlib.suppress(Exception):
            server.run()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{url}/api/v1/health", timeout=1)
            break
        except Exception:
            threading.Event().wait(0.25)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        pytest.fail("Server failed to start within 15 seconds")

    try:
        yield SimpleNamespace(url=url)
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser_context(app_server: SimpleNamespace) -> Generator[BrowserContext]:
    with sync_playwright() as playwright:
        browser: Browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        yield context
        context.close()
        browser.close()


@pytest.fixture
def page(browser_context: BrowserContext) -> Generator[Page]:
    page = browser_context.new_page()
    yield page
    page.close()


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
                    pointRadius: dataset.pointRadius,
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
                })),
                xScale: {
                    min: chart.options.scales.x.min,
                    max: chart.options.scales.x.max
                }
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
    markers = ("favicon", *tuple(marker.lower() for marker in ignore))
    return [
        error
        for error in errors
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
    page: Page, depletion: str, preservation: str, p10: str, p50: str, p90: str
) -> None:
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        depletion, timeout=10000
    )
    expect(page.locator("#swr-preservation-probability")).to_have_text(preservation)
    expect(page.locator("#swr-p10")).to_have_text(p10)
    expect(page.locator("#swr-p50")).to_have_text(p50)
    expect(page.locator("#swr-p90")).to_have_text(p90)


def _open_details(page: Page) -> None:
    page.evaluate(
        """() => {
            document.querySelectorAll('details').forEach((details) => {
                details.open = true;
            });
        }"""
    )


def _result_url(app_server: SimpleNamespace, query: str = "") -> str:
    return f"{app_server.url}/optimize?run={UUID}{query}"


def test_full_run_shows_summary_and_charts(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run()),
        (200, _completed_run()),
    ]
    errors = _track_console_errors(page)
    page.goto(f"{app_server.url}/optimize")
    empty = page.locator("#swr-empty")
    expect(empty).to_be_visible()
    expect(empty).to_contain_text("Capital not depleted")
    expect(empty).to_contain_text("Capital preserved")
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(page.locator("#data-dir")).to_have_count(0)
    expect(page.locator("#rate-min")).to_have_count(0)
    expect(page.locator("#equity-allocation")).to_have_value("100")
    expect(page.locator("#target-success-rate")).to_have_value("95")
    expect(page.locator(".swr-form-note")).to_contain_text("0% to 10%")

    page.locator("#swr-submit").click()

    expect(page).to_have_url(
        re.compile(rf"\?run={re.escape(UUID)}&target=0\.95")
    )
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text("3.20%")
    expect(page.locator("#swr-depletion-note")).to_contain_text("98.1%")
    expect(page.locator("#swr-preservation-note")).to_contain_text("95.3%")
    expect(page.locator("#swr-depletion-note")).to_contain_text(
        "Accurate to 0.1 percentage points"
    )
    expect(page.locator("#swr-preservation-note")).to_contain_text(
        "Accurate to 0.1 percentage points"
    )
    expect(page.locator("#swr-result")).to_be_visible()
    expect(page.locator("#swr-update-target")).to_be_visible()
    expect(page.locator("#swr-rate-select")).to_have_value("0.043")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
    expect(page.locator("#swr-preservation-probability")).to_have_text("85.8%")
    for selector in ("#swr-p10", "#swr-p50", "#swr-p90"):
        expect(page.locator(selector)).to_contain_text("EUR")
    expect(page.locator("#swr-curve-tbody")).to_contain_text(
        "2060 of 2099 cohorts"
    )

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
    assert [dataset["label"] for dataset in curve["datasets"]] == [
        "Capital not depleted",
        "Capital preserved",
        "Maximum rate (not depleted)",
        "Maximum rate (preserved)",
        "Target success rate",
    ]
    for dataset, counts in zip(
        curve["datasets"], (_DEPLETION_COUNTS, _PRESERVATION_COUNTS), strict=False
    ):
        assert [
            (point["x"], point["success_count"], point["total"]) for point in dataset["data"]
        ] == [(index / 10, counts[index], SIMULATIONS) for index in range(101)]
        assert [point["y"] for point in dataset["data"]] == pytest.approx(
            [counts[index] / SIMULATIONS * 100 for index in range(101)]
        )
    (depletion,), (preservation,) = (item["data"] for item in curve["datasets"][2:4])
    assert (depletion["x"], preservation["x"]) == (4.3, 3.2)
    assert (depletion["y"], preservation["y"]) == pytest.approx((98.1419723678, 95.2834683182))
    assert curve["datasets"][4]["data"] == [{"x": 0, "y": 95.0}, {"x": 10, "y": 95.0}]
    assert curve["datasets"][0]["pointRadius"] == 0
    assert curve["datasets"][1]["pointRadius"] == 0
    assert curve["xScale"] == {"min": 0, "max": 10}

    _open_details(page)
    expect(page.locator("#swr-curve-table")).to_be_visible()
    expect(page.locator("#swr-histogram-table")).to_be_visible()
    expect(page.locator("#swr-histogram-tbody tr").first).to_be_visible()

    point = _chart_point_position(page, "#swr-curve-chart", 0, 50)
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


def test_success_rate_rounds_three_of_two_thousand_half_up(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    configurations: list[dict[str, Any]] = []
    for rate_index, rate in enumerate(("0", "0.04")):
        for target_flag in (0, 1):
            configurations.append(
                {
                    "configuration_index": rate_index * 2 + target_flag,
                    "parameters": {
                        "equity_allocation": "1",
                        "horizon_years": "30",
                        "withdrawal_rate": rate,
                        "final_value_target": str(target_flag),
                    },
                    "simulations": 2000,
                    "successes": 3,
                    "lowest_final_wealth": "0",
                    "median_final_wealth": "500000",
                    "highest_final_wealth": "1000000",
                    "mean_final_wealth": "500000",
                    "worst_drawdown": 0.35,
                    "mean_max_drawdown": 0.2,
                    "currency": "EUR",
                }
            )
    fake_service.answers[("GET", f"/runs/{UUID}/results")] = [
        (200, {
            "complete": True,
            "cohorts": configurations[0]["simulations"],
            "configurations": configurations,
        })
    ]
    fake_service.query_answers[
        (
            "GET",
            f"/runs/{UUID}/highest-rates",
            (("target", "0.95"),),
        )
    ] = [(200, {
            "target": "0.95",
            "rates": [
                {
                    "parameters": {
                        "equity_allocation": "1",
                        "horizon_years": "30",
                        "final_value_target": "0",
                    },
                    "withdrawal_rate": "0.04",
                    "next_rate": None,
                    "configuration_index": 2,
                    "simulations": 2000,
                    "successes": 3,
                },
                {
                    "parameters": {
                        "equity_allocation": "1",
                        "horizon_years": "30",
                        "final_value_target": "1",
                    },
                    "withdrawal_rate": None,
                    "next_rate": None,
                    "configuration_index": None,
                    "simulations": 0,
                    "successes": None,
                },
            ],
        })]
    fake_service.query_answers[
        (
            "GET",
            f"/runs/{UUID}/outcomes",
            (("configuration_index", "2"), ("limit", "10000")),
        )
    ] = [(200, {
            "complete": True,
            "outcomes": [
                {
                    "configuration_index": 2,
                    "cohort_index": 0,
                    "cohort_date": "1966-01-01",
                    "success": False,
                    "failure_month": 120,
                    "failure_state": "depleted",
                    "final_wealth": "0",
                    "max_drawdown": 0.1,
                    "months_simulated": 120,
                }
            ],
            "next": None,
        })]
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-depletion-note")).to_contain_text(
        "Achieved success rate: 0.2%", timeout=10000
    )
    row = (
        page.locator("#swr-curve-tbody tr")
        .filter(has_text="4.00%")
        .filter(has_text="Capital not depleted")
    )
    expect(row).to_have_count(1)
    assert row.locator("td").nth(2).text_content() == "0.2%"
    expect(page.locator("#swr-preservation-probability")).to_have_text("0.2%")


def test_histogram_labels_counts_and_shares(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_result_url(app_server, "&target=0.95"))
    expect(page.locator("#swr-rate-select")).to_have_value("0.043", timeout=10000)
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    _open_details(page)

    histogram = _chart_payload(page, "#swr-histogram-chart")
    labels = histogram["labels"]
    assert labels == _HISTOGRAM_LABELS
    assert len(histogram["datasets"]) == 1
    assert histogram["datasets"][0]["label"] == "Cohorts"
    counts = histogram["datasets"][0]["data"]
    assert counts == _HISTOGRAM_COUNTS

    rows = page.locator("#swr-histogram-tbody tr")
    assert rows.count() == len(labels)
    cells = [
        [cell.strip() for cell in row.locator("td").all_inner_texts()]
        for row in rows.all()
    ]
    assert [row[0] for row in cells] == list(labels)
    assert [int(row[1]) for row in cells] == list(counts)
    assert [row[2] for row in cells] == _HISTOGRAM_SHARES


def test_changing_rate_updates_histogram(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    select = page.locator("#swr-rate-select")
    expect(select).to_have_value("0.043")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    _open_details(page)
    before_table = page.locator("#swr-histogram-tbody").inner_text().strip()
    assert before_table
    before_chart = _chart_payload(page, "#swr-histogram-chart")
    assert before_chart["datasets"][0]["data"]

    select.select_option("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "0.0%", timeout=10000
    )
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
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-rate-select")).to_have_value("0.043", timeout=10000)
    _assert_distribution_stats(page, *_RATE_0043_STATS)

    page.locator("#swr-rate-select").select_option("0.03")
    expect(page.locator("#swr-rate-select")).to_have_value("0.03")
    _assert_distribution_stats(page, *_RATE_003_STATS)


def test_rate_labels_distinguish_small_differences(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_result_url(app_server))
    select = page.locator("#swr-rate-select")
    expect(select.locator("option")).to_have_count(101, timeout=10000)
    labels = select.locator("option").all_inner_texts()
    assert len(set(labels)) == 101
    for label in ("3.10%", "3.20%", "3.30%", "4.20%"):
        assert label in labels
    expect(page.locator("#swr-curve-tbody")).to_contain_text("4.30%")
    expect(page.locator("#swr-curve-tbody")).to_contain_text("3.20%")


def test_at_range_maximum_summary(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_result_url(app_server, "&target=0.4"))
    expected = "At least 10.00% (range maximum)"
    expect(page.locator("#swr-depletion-value")).to_have_text(
        expected, timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text(expected)
    expect(page.locator("#swr-depletion-note")).to_contain_text("57.2%")


def test_none_summary(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    configs = [
        item | {"successes": 1000}
        for item in CONFIGURATIONS[:4]
    ]
    _set_answer(
        fake_service,
        "GET",
        f"/runs/{UUID}/results",
        {
            "complete": True,
            "cohorts": configs[0]["simulations"],
            "configurations": configs,
        },
    )
    _set_query_answer(
        fake_service,
        "GET",
        f"/runs/{UUID}/highest-rates",
        {"target": "0.95"},
        {"target": "0.95", "rates": []},
    )
    page.goto(_result_url(app_server))
    expected = "No rate in the range reaches 95%"
    expect(page.locator("#swr-depletion-value")).to_have_text(
        expected, timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text(expected)


def test_failed_job_shows_error(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _set_answer(
        fake_service,
        "GET",
        f"/runs/{UUID}",
        _completed_run(
            state="failed",
            error='<img src=x onerror="window.__pwned=1"> boom',
        ),
    )
    page.goto(_result_url(app_server))
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text("The optimization failed: <img")
    expect(alert.locator("img")).to_have_count(0)
    assert page.evaluate("() => window.__pwned === undefined")
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(page.locator("#swr-progress")).to_be_hidden()
    expect(page.locator("#swr-submit")).to_be_enabled()


def test_422_and_not_a_rate_search_errors(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    page.goto(f"{app_server.url}/optimize")
    alert = page.locator("#swr-alert")
    equity = page.locator("#equity-allocation")

    equity.fill("150")
    page.locator("#swr-submit").click()
    expect(alert).to_be_visible()
    expect(alert).to_contain_text(
        "Equity allocation (%): must be at most 100"
    )
    expect(equity).to_have_attribute("aria-invalid", "true")
    assert "must be at most 100" in _described_text(page, equity)
    expect(page.locator("#equity-allocation-error")).to_have_text(
        "must be at most 100"
    )
    expect(equity).to_be_focused()
    expect(page.locator("#swr-result")).to_be_hidden()
    assert _fake_requests(fake_service, "/runs", "POST") == []

    equity.fill("100")
    initial = page.locator("#initial-wealth")
    initial.fill("1.234")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text(
        "Initial wealth (EUR): must have at most 2 decimal places"
    )
    expect(initial).to_have_attribute("aria-invalid", "true")
    expect(initial).to_be_focused()
    assert _fake_requests(fake_service, "/runs", "POST") == []


def test_percent_validation_messages_use_percent_digits(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/optimize")
    alert = page.locator("#swr-alert")
    equity = page.locator("#equity-allocation")

    equity.fill("150")
    page.locator("#swr-submit").click()
    expect(alert).to_contain_text(
        "Equity allocation (%): must be at most 100"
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
    page.goto(f"{app_server.url}/optimize")
    posted: list[str] = []

    def _on_request(request: Any) -> None:
        if request.method == "POST" and request.url.endswith("/api/v1/optimize"):
            posted.append(request.url)

    page.on("request", _on_request)
    equity = page.locator("#equity-allocation")
    submit = page.locator("#swr-submit")

    equity.fill("1e99999999")
    submit.click()
    expect(page.locator("#equity-allocation-error")).to_have_text(
        "Enter a number, for example 3.25"
    )
    expect(equity).to_have_attribute("aria-invalid", "true")
    assert "Enter a number, for example 3.25" in _described_text(page, equity)
    expect(equity).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []

    equity.fill("100")
    horizon = page.locator("#horizon-years")
    horizon.fill("30.5")
    submit.click()
    expect(page.locator("#horizon-years-error")).to_contain_text("whole number")
    expect(horizon).to_have_attribute("aria-invalid", "true")
    expect(horizon).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []

    horizon.fill("30")
    initial = page.locator("#initial-wealth")
    initial.fill("9" * 33)
    submit.click()
    expect(page.locator("#initial-wealth-error")).to_have_text(
        "Enter a number, for example 3.25"
    )
    expect(initial).to_be_focused()
    expect(submit).to_be_enabled()
    assert posted == []


def test_exact_json_sent_for_non_trivial_percents(
    page: Page, app_server: SimpleNamespace
) -> None:
    captured: list[dict[str, Any]] = []
    endpoint = re.compile(rf"^{re.escape(app_server.url)}/api/v1/optimize$")

    def _capture(route: Any) -> None:
        captured.append(route.request.post_data_json)
        route.fulfill(
            status=422,
            content_type="application/json",
            body=json.dumps(
                {
                    "detail": [
                        {
                            "type": "value_error",
                            "loc": ["body"],
                            "msg": "Value error, equity_allocation is not valid",
                            "input": {},
                            "ctx": {"error": {}},
                        }
                    ]
                }
            ),
        )

    page.route(endpoint, _capture)
    page.goto(f"{app_server.url}/optimize")
    page.locator("#equity-allocation").fill("3.125")
    page.locator("#initial-wealth").fill("1000000.05")
    page.locator("#target-success-rate").fill("99.5")
    page.locator("#swr-submit").click()
    expect(page.locator("#swr-alert")).to_be_visible()
    assert len(captured) == 1
    assert captured[0] == {
        "equity_allocation": "0.03125",
        "horizon_years": "30",
        "initial_wealth": "1000000.05",
    }


def test_page_without_the_chart_library(
    page: Page, app_server: SimpleNamespace
) -> None:
    library_requests: list[str] = []

    def _block_library(route: Any) -> None:
        library_requests.append(route.request.url)
        route.abort()

    page.route("**/static/vendor/**", _block_library)
    errors = _track_console_errors(page)
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "1.9%", timeout=10000
    )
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
    assert len(library_requests) == 1
    assert "chart-4.4.7.umd.js" in library_requests[0]
    assert _unexpected_console_errors(errors, ("net::err_failed",)) == []


def test_failed_distribution_then_good(
    page: Page, app_server: SimpleNamespace
) -> None:
    errors = _track_console_errors(page)
    state = {"failed": False}

    def _fail_once(route: Any) -> None:
        if not state["failed"]:
            state["failed"] = True
            route.fulfill(
                status=500,
                content_type="application/json",
                body=json.dumps(
                    {
                        "detail": {
                            "error": {
                                "code": "INTERNAL",
                                "message": "Distribution unavailable.",
                            }
                        }
                    }
                ),
            )
        else:
            route.continue_()

    page.goto(_result_url(app_server))
    expect(page.locator("#swr-rate-select")).to_have_value(
        "0.043", timeout=10000
    )
    _assert_distribution_stats(page, *_RATE_0043_STATS)
    _open_details(page)

    distribution_pattern = re.compile(
        rf"/api/v1/optimize/{re.escape(UUID)}/distribution\?"
    )
    page.route(distribution_pattern, _fail_once)
    page.locator("#swr-rate-select").select_option("0.03")
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text("Distribution unavailable.")
    for selector in (
        "#swr-depletion-probability",
        "#swr-preservation-probability",
        "#swr-p10",
        "#swr-p50",
        "#swr-p90",
    ):
        expect(page.locator(selector)).to_have_text("—")
    expect(page.locator("#swr-histogram-tbody tr")).to_have_count(0)

    page.locator("#swr-rate-select").select_option("0.032")
    expect(alert).to_be_hidden(timeout=10000)
    _assert_distribution_stats(
        page, "1.1%", "95.3%", "268,900 EUR", "688,500 EUR", "1,108,100 EUR"
    )
    expect(page.locator("#swr-histogram-tbody tr").first).to_be_visible()
    assert _unexpected_console_errors(errors, ("status of 500",)) == []


def test_cancel_while_fake_blocks(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run()),
        (200, _running_run()),
        (200, _completed_run(state="cancelled", batches_completed=4)),
    ]
    _set_answer(
        fake_service,
        "POST",
        f"/runs/{UUID}/cancel",
        _running_run(),
    )
    page.goto(f"{app_server.url}/optimize")
    page.locator("#swr-submit").click()

    expect(page.locator("#swr-progress-text")).to_contain_text(
        "Simulating rates:", timeout=10000
    )
    cancel_button = page.locator("#swr-cancel")
    expect(cancel_button).to_be_visible()
    cancel_button.click()

    expect(page.locator("#swr-progress-text")).to_have_text(
        "Cancelling…", timeout=5000
    )
    expect(page.locator("#swr-progress-text")).to_have_text(
        "Cancelled", timeout=10000
    )
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(cancel_button).to_be_hidden()


def test_cancel_409_polls_final_state(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    errors = _track_console_errors(page)
    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run()),
        (200, _completed_run()),
    ]
    _set_answer(
        fake_service,
        "POST",
        f"/runs/{UUID}/cancel",
        {
            "error": {
                "code": "INVALID_STATE",
                "message": "Run is already in terminal state 'completed'.",
            }
        },
        409,
    )
    page.goto(f"{app_server.url}/optimize")
    page.locator("#swr-submit").click()
    expect(page.locator("#swr-progress-text")).to_contain_text(
        "Simulating rates:", timeout=10000
    )
    page.locator("#swr-cancel").click()
    expect(page.locator("#swr-alert")).to_be_hidden(timeout=10000)
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    assert _fake_requests(fake_service, f"/runs/{UUID}/cancel", "POST")
    assert _unexpected_console_errors(errors, ("status of 409",)) == []


def test_cancel_failure_restores_progress(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    errors = _track_console_errors(page)
    _set_answer(fake_service, "GET", f"/runs/{UUID}", _running_run())
    page.goto(_result_url(app_server))
    progress_text = page.locator("#swr-progress-text")
    expect(progress_text).to_contain_text("Simulating rates:", timeout=10000)
    before_text = progress_text.inner_text()
    cancel_pattern = re.compile(
        rf"/api/v1/(?:optimize/{re.escape(UUID)}/cancel|runs/{re.escape(UUID)}/cancel)$"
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
        "Could not cancel the run", timeout=5000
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


def test_keyboard_cancel_and_rate_selector(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run()),
        (200, _running_run()),
        (200, _completed_run(state="cancelled", batches_completed=4)),
    ]
    _set_answer(
        fake_service,
        "POST",
        f"/runs/{UUID}/cancel",
        _running_run(),
    )
    page.goto(f"{app_server.url}/optimize")
    page.locator("#swr-submit").click()
    expect(page.locator("#swr-progress-text")).to_contain_text(
        "Simulating rates:", timeout=10000
    )
    _tab_to(page, "swr-cancel")
    page.keyboard.press("Enter")
    expect(page.locator("#swr-progress-text")).to_have_text(
        "Cancelling…", timeout=5000
    )
    expect(page.locator("#swr-progress-text")).to_have_text(
        "Cancelled", timeout=10000
    )

    _set_answer(fake_service, "GET", f"/runs/{UUID}", _completed_run())
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-rate-select")).to_have_value(
        "0.043", timeout=10000
    )
    _tab_to(page, "swr-rate-select")
    page.keyboard.press("Home")
    expect(page.locator("#swr-rate-select")).to_have_value("0")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "0.0%", timeout=10000
    )


def test_reload_resumes_from_url_and_active_polling(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    page.goto(_result_url(app_server, "&target=0.95"))
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    assert f"run={UUID}" in page.url
    assert "target=0.95" in page.url

    page.reload()
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    expect(page.locator("#swr-result")).to_be_visible()

    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run()),
        (200, _running_run()),
        (200, _completed_run()),
    ]
    page.goto(_result_url(app_server, "&target=0.95"))
    expect(page.locator("#swr-progress-text")).to_contain_text(
        "Simulating rates:", timeout=10000
    )
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )


def test_unknown_job_message(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _set_answer(
        fake_service,
        "GET",
        f"/runs/{MISSING_RUN_ID}",
        {"error": {"code": "RUN_NOT_FOUND", "message": "Run not found."}},
        404,
    )
    page.goto(f"{app_server.url}/optimize?run={MISSING_RUN_ID}")
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_have_text("This run is not known to the service.")
    expect(page.locator("#swr-result")).to_be_hidden()


def test_keyboard_only_submit(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/optimize")
    _tab_to(page, "equity-allocation")
    page.keyboard.press("Control+A")
    page.keyboard.type("150")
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
        "Equity allocation (%): must be at most 100", timeout=10000
    )


def test_no_horizontal_overflow(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.set_viewport_size({"width": 375, "height": 800})
    try:
        page.goto(_result_url(app_server))
        expect(page.locator("#swr-depletion-value")).to_have_text(
            "4.30%", timeout=10000
        )
        _wait_for_nonblank_canvas(page, "#swr-curve-chart")
        _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
        _open_details(page)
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
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _set_answer(fake_service, "GET", f"/runs/{UUID}", _running_run())
    page.set_viewport_size({"width": 375, "height": 800})
    try:
        page.goto(f"{app_server.url}/optimize")
        page.locator("#equity-allocation").fill("150")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-alert")).to_be_visible()
        expect(page.locator("#equity-allocation-error")).to_be_visible()
        _assert_no_overflow(page)

        page.locator("#equity-allocation").fill("100")
        page.locator("#swr-submit").click()
        expect(page.locator("#swr-progress-text")).to_contain_text(
            "Simulating rates:", timeout=10000
        )
        expect(page.locator("#swr-cancel")).to_be_visible()
        _assert_no_overflow(page)
    finally:
        page.set_viewport_size({"width": 1920, "height": 1080})


def test_no_console_errors(
    page: Page, app_server: SimpleNamespace
) -> None:
    errors = _track_console_errors(page)
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    _wait_for_nonblank_canvas(page, "#swr-curve-chart")
    _wait_for_nonblank_canvas(page, "#swr-histogram-chart")
    page.locator("#swr-rate-select").select_option("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "0.0%", timeout=10000
    )
    assert _unexpected_console_errors(errors) == []


def test_restore_from_url_loads_run_and_target(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    page.goto(_result_url(app_server, "&target=0.99"))
    expect(page.locator("#target-success-rate")).to_have_value("99")
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "3.00%", timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text(
        "No rate in the range reaches 99%"
    )
    assert _fake_requests(fake_service, "/runs", "POST") == []
    queries = _fake_queries(fake_service, f"/runs/{UUID}/highest-rates")
    assert {"target": "0.99"} in queries


def test_update_target_reuses_run(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text("3.20%")
    expect(page.locator("#target-success-rate")).to_have_value("95")

    page.locator("#target-success-rate").fill("99")
    page.locator("#swr-update-target").click()

    expect(page.locator("#swr-depletion-value")).to_have_text(
        "3.00%", timeout=10000
    )
    expect(page.locator("#swr-preservation-value")).to_have_text(
        "No rate in the range reaches 99%"
    )
    assert f"run={UUID}" in page.url
    assert "target=0.99" in page.url
    assert _fake_requests(fake_service, "/runs", "POST") == []
    queries = _fake_queries(fake_service, f"/runs/{UUID}/highest-rates")
    assert {"target": "0.99"} in queries
    expect(page.locator("#swr-rate-select")).to_have_value("0.03")
    expect(page.locator("#swr-depletion-probability")).to_have_text(
        "0.0%", timeout=10000
    )


def test_a_target_out_of_range_starts_no_run(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    page.goto(f"{app_server.url}/optimize")
    target = page.locator("#target-success-rate")
    for value in ("0", "150", "95.12345"):
        target.fill(value)
        page.locator("#swr-submit").click()
        expect(page.locator("#target-success-rate-error")).to_contain_text("at most 100")
        expect(target).to_be_focused()
    assert _fake_requests(fake_service, "/runs", "POST") == []


def test_a_stopped_service_says_how_to_start_it(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    message = "fbf-api does not answer.\nTo start it: fbf-api serve"
    _set_answer(
        fake_service,
        "GET",
        f"/runs/{UUID}",
        {"error": {"code": "service_unavailable", "message": message}},
        503,
    )
    page.goto(_result_url(app_server))
    expect(page.locator("#swr-alert")).to_contain_text(
        "To start it: fbf-api serve", timeout=10000
    )
    expect(page.locator("#swr-submit")).to_be_enabled()


def test_run_not_a_rate_search_shows_results_link(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    configurations = [
        CONFIGURATIONS[0],
        CONFIGURATIONS[2],
    ]
    _set_answer(
        fake_service,
        "GET",
        f"/runs/{UUID}/results",
        {
            "complete": True,
            "cohorts": configurations[0]["simulations"],
            "configurations": configurations,
        },
    )
    page.goto(_result_url(app_server))
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text("The run does not have both targets.")
    link = alert.locator("a")
    expect(link).to_have_attribute("href", f"/results/{UUID}")
    expect(link).to_have_text("View the run results")
    expect(page.locator("#swr-result")).to_be_hidden()


def test_service_stopped_shows_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    errors = _track_console_errors(page)
    result_pattern = re.compile(
        rf"^{re.escape(app_server.url)}/api/v1/optimize/{re.escape(UUID)}/result\?"
    )

    def _abort(route: Any) -> None:
        route.abort("failed")

    page.route(result_pattern, _abort)
    page.goto(_result_url(app_server))
    alert = page.locator("#swr-alert")
    expect(alert).to_be_visible(timeout=10000)
    expect(alert).to_contain_text(
        "Could not load the SWR result from the server."
    )
    expect(page.locator("#swr-result")).to_be_hidden()
    expect(page.locator("#swr-progress")).to_be_hidden()
    expect(page.locator("#swr-submit")).to_be_enabled()
    assert _unexpected_console_errors(errors, ("net::err_failed",)) == []


def test_paused_run_shows_paused_and_keeps_polling(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{UUID}")] = [
        (200, _running_run(state="paused")),
        (200, _running_run(state="paused")),
        (200, _completed_run()),
    ]
    page.goto(_result_url(app_server))
    progress_text = page.locator("#swr-progress-text")
    expect(progress_text).to_have_text("Paused", timeout=10000)
    expect(page.locator("#swr-progress")).to_be_visible()
    expect(page.locator("#swr-run-link")).to_be_visible()
    expect(page.locator("#swr-depletion-value")).to_have_text(
        "4.30%", timeout=10000
    )
