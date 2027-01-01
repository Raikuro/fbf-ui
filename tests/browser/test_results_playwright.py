"""Playwright browser tests for the results dashboard and runs navigation."""

from __future__ import annotations

import contextlib
import copy
import socket
import threading
import urllib.request
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any, cast

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

APP_HOST = "127.0.0.1"
RUN_ID = "11111111-1111-4111-8111-111111111111"
MISSING_RUN_ID = "99999999-9999-4999-8999-999999999999"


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


def _run(**changes: Any) -> dict[str, Any]:
    return {
        "uuid": RUN_ID,
        "study_name": "Browser study",
        "state": "completed",
        "units": 16,
        "batches_total": 8,
        "batches_completed": 8,
        "progress_percentage": 100.0,
        "definition_hash": "d" * 64,
        "data_hash": "e" * 64,
        "core_version": "0.1.0.dev0",
        "created_at": "2026-12-29T10:00:00+00:00",
        "started_at": "2026-12-29T10:00:01+00:00",
        "finished_at": "2026-12-29T10:01:00+00:00",
        "error": None,
    } | changes


def _dates(count: int) -> list[str]:
    return [f"2000-{month:02d}-01" for month in range(1, count + 1)]


def _build_config_data() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = []
    for allocation in ("0.3", "0.7"):
        for rate in ("0.03", "0.05"):
            for horizon in (20, 30):
                index = len(data)
                count = 5 if horizon == 20 else 3
                base = 100_000 * (index + 2)
                outcomes: list[dict[str, Any]] = []
                for cohort_index, cohort_date in enumerate(_dates(count)):
                    failed = cohort_index == 0 or (
                        rate == "0.05" and cohort_index == 1
                    )
                    if failed:
                        wealth = base + cohort_index * 50_000
                        failure_month = 120 + cohort_index * 12
                        failure_state = "depleted"
                        drawdown = 0.4 + cohort_index * 0.05
                        months = failure_month
                    else:
                        wealth = base + cohort_index * 100_000
                        failure_month = None
                        failure_state = None
                        drawdown = 0.05 * cohort_index
                        months = horizon * 12 + 1
                    outcomes.append(
                        {
                            "configuration_index": index,
                            "cohort_index": cohort_index,
                            "cohort_date": cohort_date,
                            "success": not failed,
                            "failure_month": failure_month,
                            "failure_state": failure_state,
                            "final_wealth": str(wealth),
                            "max_drawdown": drawdown,
                            "months_simulated": months,
                        }
                    )
                wealth_values = sorted(int(item["final_wealth"]) for item in outcomes)
                successes = sum(1 for item in outcomes if item["success"])
                data.append(
                    {
                        "index": index,
                        "parameters": {
                            "equity_allocation": allocation,
                            "withdrawal_rate": rate,
                            "horizon_years": horizon,
                            "inflation": "0.02",
                        },
                        "config": {
                            "configuration_index": index,
                            "parameters": {
                                "equity_allocation": allocation,
                                "withdrawal_rate": rate,
                                "horizon_years": horizon,
                                "inflation": "0.02",
                            },
                            "simulations": count,
                            "successes": successes,
                            "lowest_final_wealth": str(wealth_values[0]),
                            "median_final_wealth": str(
                                wealth_values[len(wealth_values) // 2]
                            ),
                            "highest_final_wealth": str(wealth_values[-1]),
                            "mean_final_wealth": str(
                                sum(wealth_values) // len(wealth_values)
                            ),
                            "worst_drawdown": max(
                                item["max_drawdown"]
                                for item in outcomes
                                if item["max_drawdown"] is not None
                            ),
                            "mean_max_drawdown": sum(
                                item["max_drawdown"]
                                for item in outcomes
                                if item["max_drawdown"] is not None
                            )
                            / len(
                                [
                                    item
                                    for item in outcomes
                                    if item["max_drawdown"] is not None
                                ]
                            ),
                            "currency": "EUR",
                        },
                        "outcomes": outcomes,
                    }
                )
    return data


CONFIG_DATA = _build_config_data()


def _trajectory_answer(index: int, outcome: dict[str, Any]) -> dict[str, Any]:
    cohort_index = outcome["cohort_index"]
    count = 5 + cohort_index % 3
    base = 100_000 * (index + 2) + cohort_index * 10_000
    months = [
        {
            "date": f"2000-{month + 1:02d}-01",
            "wealth": str(base + month * 1_000),
        }
        for month in range(count)
    ]
    return {
        "configuration_index": index,
        "first_cohort": cohort_index,
        "cohorts": [
            {
                "cohort_index": cohort_index,
                "cohort_date": outcome["cohort_date"],
                "outcome": {
                    "configuration_index": index,
                    "cohort_index": cohort_index,
                    "success": outcome["success"],
                    "failure_month": outcome["failure_month"],
                    "failure_state": outcome["failure_state"],
                    "final_wealth": outcome["final_wealth"],
                    "max_drawdown": outcome["max_drawdown"],
                    "months_simulated": outcome["months_simulated"],
                },
                "months": months,
            }
        ],
    }


def _install_complete(fake: FakeService) -> None:
    run = _run()
    fake.answer("GET", "/runs", {"runs": [run], "next": None})
    fake.answer("GET", f"/runs/{RUN_ID}", run)
    fake.answer(
        "GET",
        f"/runs/{RUN_ID}/results",
        {
            "complete": True,
            "cohorts": 5,
            "configurations": [item["config"] for item in CONFIG_DATA],
        },
    )
    for item in CONFIG_DATA:
        index = item["index"]
        fake.answer_query(
            "GET",
            f"/runs/{RUN_ID}/outcomes",
            {"configuration_index": str(index), "limit": "10000"},
            {"complete": True, "outcomes": item["outcomes"], "next": None},
        )
        for outcome in item["outcomes"]:
            fake.answer_query(
                "GET",
                f"/runs/{RUN_ID}/trajectories",
                {
                    "configuration_index": str(index),
                    "first_cohort": str(outcome["cohort_index"]),
                    "cohorts": "1",
                },
                _trajectory_answer(index, outcome),
            )


@pytest.fixture(autouse=True)
def _reset_fake(fake_service: FakeService) -> None:
    fake_service.answers.clear()
    fake_service.query_answers.clear()
    fake_service.requests.clear()
    fake_service.headers.clear()
    _install_complete(fake_service)


def _open(page: Page, app_server: SimpleNamespace, run_id: str = RUN_ID) -> None:
    page.goto(f"{app_server.url}/results/{run_id}")


def _wait_for_chart(page: Page, canvas_id: str) -> None:
    page.wait_for_function(
        """(id) => {
            const canvas = document.getElementById(id);
            return Boolean(canvas && window.Chart && window.Chart.getChart(canvas));
        }""",
        arg=canvas_id,
        timeout=20000,
    )


def _wait_for_trajectories(page: Page) -> None:
    """Wait for the last requests of the page, so that none reaches the service in the next test."""
    _wait_for_chart(page, "trajectory-chart")


def _wait_for_selector(page: Page) -> None:
    page.wait_for_function(
        "document.querySelector('#p11-param-select').options.length > 1",
        timeout=20000,
    )


def _datasets(page: Page, canvas_id: str) -> list[dict[str, Any]]:
    _wait_for_chart(page, canvas_id)
    datasets: list[dict[str, Any]] = page.evaluate(
        """(id) => {
            const chart = window.Chart.getChart(document.getElementById(id));
            return chart.data.datasets.map((dataset) => ({
                label: dataset.label,
                data: dataset.data,
            }));
        }""",
        canvas_id,
    )
    return datasets


def _chart_labels(page: Page, canvas_id: str) -> list[Any]:
    _wait_for_chart(page, canvas_id)
    labels: list[Any] = page.evaluate(
        """(id) => {
            const chart = window.Chart.getChart(document.getElementById(id));
            return Array.from(chart.data.labels || []);
        }""",
        canvas_id,
    )
    return labels


def _fake_requests(fake: FakeService, path_suffix: str) -> list[dict[str, Any]]:
    return [
        {"path": request.path, "query": request.query}
        for request in fake.requests
        if request.path.endswith(path_suffix)
    ]


# ===========================================================================
# 1. Runs page -> run detail -> results navigation
# ===========================================================================


def test_runs_page_links_to_detail_and_results(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/runs")
    expect(page.locator("#runs-table")).to_be_visible()
    row_link = page.locator(f"#runs-body a[href='/runs/{RUN_ID}']")
    expect(row_link).to_be_visible()
    row_link.click()
    expect(page).to_have_url(f"{app_server.url}/runs/{RUN_ID}")
    expect(page.locator("#run-card")).to_be_visible()
    expect(page.locator("#run-metadata")).to_contain_text("d" * 64)
    expect(page.locator("#run-metadata")).to_contain_text("e" * 64)
    expect(page.locator("#results-link")).to_have_attribute("href", f"/results/{RUN_ID}")
    page.locator("#results-link").click()
    expect(page).to_have_url(f"{app_server.url}/results/{RUN_ID}")
    expect(page.locator("#summary-card")).to_be_visible()


# ===========================================================================
# 2. Results page states
# ===========================================================================


def test_result_dashboard_loads(page: Page, app_server: SimpleNamespace) -> None:
    _open(page, app_server)
    expect(page.locator("#result-title")).to_be_visible()
    expect(page.locator("#result-title")).to_contain_text("Browser study")


def test_not_completed_run_shows_state_without_fetching_results(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    running = _run(state="running", batches_completed=3, progress_percentage=37.5)
    fake_service.answers[("GET", f"/runs/{RUN_ID}")] = [(200, running)]
    _open(page, app_server)
    expect(page.locator("#result-state")).to_be_visible()
    expect(page.locator("#result-state-value")).to_have_text("running")
    expect(page.locator("#result-state-run-link")).to_have_attribute(
        "href", f"/runs/{RUN_ID}"
    )
    expect(page.locator("#configuration-card")).to_be_hidden()
    expect(page.locator("#summary-card")).to_be_hidden()
    expect(page.locator("#cohort-heatmap-card")).to_be_hidden()
    assert _fake_requests(fake_service, f"/runs/{RUN_ID}/results") == []


def test_error_state_for_missing_run(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.refuse("GET", f"/runs/{MISSING_RUN_ID}", 404, "Run not found")
    _open(page, app_server, MISSING_RUN_ID)
    expect(page.locator("#error-card")).to_be_visible()
    expect(page.locator("#error-message")).to_contain_text("Run not found")


# ===========================================================================
# 3. Configuration selector and whole-page update
# ===========================================================================


def test_selector_populated_with_changing_parameters_only(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    _wait_for_selector(page)
    select = page.locator("#p11-param-select")
    assert select.locator("option").count() == 8
    first_label = select.locator("option").first.text_content()
    assert first_label is not None
    assert "equity_allocation" in first_label
    assert "withdrawal_rate" in first_label
    assert "horizon_years" in first_label
    assert "inflation" not in first_label


def test_success_rate_rounds_three_of_two_thousand_half_up(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    configurations = [item["config"] for item in CONFIG_DATA]
    configurations[0] = configurations[0] | {
        "simulations": 2000,
        "successes": 3,
    }
    fake_service.answers[("GET", f"/runs/{RUN_ID}/results")] = [
        (200, {
            "complete": True,
            "cohorts": configurations[0]["simulations"],
            "configurations": configurations,
        })
    ]
    _open(page, app_server)
    expect(page.locator("#summary-grid")).to_contain_text("0.2%", timeout=10000)


def test_changing_configuration_updates_summary_charts_and_url(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _open(page, app_server)
    _wait_for_selector(page)
    expect(page.locator("#summary-card")).to_be_visible()
    first_summary = page.locator("#summary-grid").text_content()
    expect(page.locator("#summary-grid")).to_contain_text("80.0%")
    expect(page.locator("#summary-grid")).to_contain_text("EUR")

    page.locator("#p11-param-select").select_option("2")
    page.wait_for_function(
        """(oldText) => {
            const text = document.querySelector('#summary-grid').textContent;
            return text && text !== oldText;
        }""",
        arg=first_summary,
        timeout=15000,
    )
    assert "configuration=2" in page.url
    expect(page.locator("#p11-param-select")).to_have_value("2")
    expect(page.locator("#summary-grid")).to_contain_text("400,000 EUR")
    _wait_for_chart(page, "wealth-chart")
    assert any(
        request["query"]["configuration_index"] == "2"
        for request in _fake_requests(fake_service, "/outcomes")
    )


def test_configuration_query_parameter_selects_initial_configuration(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/results/{RUN_ID}?configuration=2")
    _wait_for_selector(page)
    expect(page.locator("#p11-param-select")).to_have_value("2")
    expect(page.locator("#summary-grid")).to_contain_text("withdrawal_rate")


# ===========================================================================
# 4. Charts
# ===========================================================================


def test_wealth_and_failure_charts_render(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    expect(page.locator("#wealth-card")).to_be_visible()
    expect(page.locator("#failure-card")).to_be_visible()
    _wait_for_chart(page, "wealth-chart")
    _wait_for_chart(page, "failure-chart")
    wealth = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('wealth-chart'));
            return {labels: chart.data.labels, values: chart.data.datasets[0].data};
        }"""
    )
    assert wealth["labels"] == ["Min", "P10", "P25", "Median", "P75", "P90", "Max"]
    assert wealth["values"][0] == 200000.0
    assert wealth["values"][-1] == 600000.0
    failure = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('failure-chart'));
            return {labels: chart.data.labels, values: chart.data.datasets[0].data};
        }"""
    )
    assert failure["labels"] == ["Month 120"]
    assert failure["values"] == [1]


def test_wealth_chart_values_match_percentiles(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    _wait_for_trajectories(page)
    labels = _chart_labels(page, "wealth-chart")
    values = _datasets(page, "wealth-chart")[0]["data"]

    assert labels == ["Min", "P10", "P25", "Median", "P75", "P90", "Max"]
    assert values == pytest.approx(
        [200000, 240000, 300000, 400000, 500000, 560000, 600000]
    )


def test_failure_chart_shows_both_failure_months(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/results/{RUN_ID}?configuration=2")
    _wait_for_trajectories(page)
    labels = _chart_labels(page, "failure-chart")
    values = _datasets(page, "failure-chart")[0]["data"]

    assert labels == ["Month 120", "Month 132"]
    assert values == [1, 1]


def test_failure_chart_shows_no_failures(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    outcomes = copy.deepcopy(CONFIG_DATA[0]["outcomes"])
    for outcome in outcomes:
        outcome["success"] = True
        outcome["failure_month"] = None
        outcome["failure_state"] = None
    outcomes_path = f"/runs/{RUN_ID}/outcomes"
    fake_service.query_answers.pop(
        (
            "GET",
            outcomes_path,
            (("configuration_index", "0"), ("limit", "10000")),
        ),
        None,
    )
    fake_service.answer_query(
        "GET",
        outcomes_path,
        {"configuration_index": "0", "limit": "10000"},
        {"complete": True, "outcomes": outcomes, "next": None},
    )

    _open(page, app_server)
    _wait_for_trajectories(page)
    assert _chart_labels(page, "failure-chart") == ["No Failures"]
    assert _datasets(page, "failure-chart")[0]["data"] == [0]
    expect(page.locator("#error-card")).to_be_hidden()
    expect(page.locator("#statistics-error")).to_be_hidden()


def test_wealth_chart_tooltip_shows_currency(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    _wait_for_trajectories(page)
    _wait_for_chart(page, "wealth-chart")
    tooltip = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('wealth-chart'));
            const callback = chart.options.plugins.tooltip.callbacks.label;
            return callback({parsed: {y: 600000}});
        }"""
    )
    assert tooltip == "600,000 EUR"


# ===========================================================================
# 5. Trajectories
# ===========================================================================


def test_notable_trajectories_load_in_sequence(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _open(page, app_server)
    expect(page.locator("#trajectory-card")).to_be_visible()
    datasets = _datasets(page, "trajectory-chart")
    assert [dataset["label"] for dataset in datasets] == [
        "Lowest, 2000-01",
        "Median, 2000-03",
        "Highest, 2000-05",
    ]
    assert [len(dataset["data"]) for dataset in datasets] == [5, 7, 6]
    labels = _chart_labels(page, "trajectory-chart")
    assert labels == list(range(max(len(d["data"]) for d in datasets)))
    queries = _fake_requests(fake_service, "/trajectories")
    assert [query["query"]["first_cohort"] for query in queries[:3]] == ["0", "2", "4"]


def test_start_month_adds_and_replaces_the_fourth_line(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    expect(page.locator("#trajectory-card")).to_be_visible()
    expect(page.locator("#trajectory-start-month option")).to_have_count(6)
    select = page.locator("#trajectory-start-month")
    select.select_option("1")
    page.wait_for_function(
        """() => {
            const chart = Chart.getChart(document.getElementById('trajectory-chart'));
            return chart && chart.data.datasets.some(d => d.label.startsWith('Start month'));
        }""",
        timeout=15000,
    )
    labels = [item["label"] for item in _datasets(page, "trajectory-chart")]
    assert labels == [
        "Lowest, 2000-01",
        "Median, 2000-03",
        "Highest, 2000-05",
        "Start month, 2000-02",
    ]

    select.select_option("3")
    page.wait_for_function(
        """() => {
            const chart = Chart.getChart(document.getElementById('trajectory-chart'));
            return chart && chart.data.datasets.some(d => d.label === 'Start month, 2000-04');
        }""",
        timeout=15000,
    )
    labels = [item["label"] for item in _datasets(page, "trajectory-chart")]
    assert labels.count("Start month, 2000-04") == 1
    assert labels.count("Start month, 2000-02") == 0
    assert len(labels) == 4

    select.select_option("2")
    page.wait_for_function(
        """() => {
            const chart = Chart.getChart(document.getElementById('trajectory-chart'));
            return chart && chart.data.datasets.length === 3;
        }""",
        timeout=15000,
    )
    labels = [item["label"] for item in _datasets(page, "trajectory-chart")]
    assert labels == [
        "Lowest, 2000-01",
        "Median, 2000-03",
        "Highest, 2000-05",
    ]


def test_partial_trajectory_failure_keeps_arrived_lines_and_shows_message(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.query_answers[
        (
            "GET",
            f"/runs/{RUN_ID}/trajectories",
            (
                ("cohorts", "1"),
                ("configuration_index", "0"),
                ("first_cohort", "2"),
            ),
        )
    ] = [
        (
            500,
            {"error": {"code": "trajectory_failed", "message": "Median trajectory missing"}},
        )
    ]
    _open(page, app_server)
    expect(page.locator("#trajectory-error")).to_be_visible()
    expect(page.locator("#trajectory-error")).to_contain_text("Median trajectory missing")
    labels = [item["label"] for item in _datasets(page, "trajectory-chart")]
    assert labels == ["Lowest, 2000-01", "Highest, 2000-05"]

    page.locator("#trajectory-start-month").select_option("1")
    page.wait_for_function(
        """() => {
            const chart = Chart.getChart(document.getElementById('trajectory-chart'));
            return chart && chart.data.datasets.length === 3;
        }""",
        timeout=15000,
    )
    labels = [item["label"] for item in _datasets(page, "trajectory-chart")]
    assert labels == [
        "Lowest, 2000-01",
        "Highest, 2000-05",
        "Start month, 2000-02",
    ]
    expect(page.locator("#trajectory-error")).to_contain_text("Median trajectory missing")


# ===========================================================================
# 6. Cohort heatmap
# ===========================================================================


def test_heatmap_renders_with_full_dates_and_skips_null_cells(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    expect(page.locator("#cohort-heatmap-card")).to_be_visible()
    _wait_for_chart(page, "cohort-heatmap-chart")
    expect(page.locator("#p11-heatmap-container")).to_be_visible()
    canvas = page.locator("#cohort-heatmap-chart")
    box = canvas.bounding_box()
    assert box is not None
    assert box["width"] > 400
    assert box["height"] > 200

    heatmap = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('cohort-heatmap-chart'));
            const labels = chart.scales.x.getLabels();
            const tick = chart.scales.x.options.ticks.callback.call(chart.scales.x, 0);
            return {
                labels,
                tick,
                points: chart.data.datasets[0].data,
            };
        }"""
    )
    assert heatmap["labels"] == _dates(5)
    assert heatmap["tick"] == "2000"
    points = heatmap["points"]
    assert len(points) == 8
    assert any(
        point["cohort"] == "2000-05-01" and point["horizon"] == 20
        for point in points
    )
    assert not any(
        point["cohort"] == "2000-05-01" and point["horizon"] == 30
        for point in points
    )
    summary = page.locator("#p11-summary")
    expect(summary).to_be_visible()
    expect(summary).to_contain_text("successful")
    expect(summary).to_contain_text("failed")
    expect(summary).to_contain_text("total")


def test_heatmap_tooltip_shows_status_failure_month_and_wealth(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    _wait_for_chart(page, "cohort-heatmap-chart")
    tooltip = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('cohort-heatmap-chart'));
            const data = chart.data.datasets[0].data;
            const failure = data.find(point => point.v === 0);
            const success = data.find(point => point.v === 1);
            const callbacks = chart.options.plugins.tooltip.callbacks;
            return {
                failureTitle: callbacks.title([{raw: failure}]),
                failureLabel: callbacks.label({raw: failure}),
                successLabel: callbacks.label({raw: success}),
            };
        }"""
    )
    assert "2000-01-01 | 20 years" in tooltip["failureTitle"]
    assert "Status: FAILURE" in tooltip["failureLabel"]
    assert "Failure Month: 120" in tooltip["failureLabel"]
    assert any("Terminal Wealth:" in line for line in tooltip["failureLabel"])
    assert any("EUR" in line for line in tooltip["failureLabel"])
    assert "Status: SUCCESS" in tooltip["successLabel"]


def test_heatmap_renders_on_small_screen(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.set_viewport_size({"width": 768, "height": 1024})
    _open(page, app_server)
    _wait_for_chart(page, "cohort-heatmap-chart")
    box = page.locator("#cohort-heatmap-chart").bounding_box()
    assert box is not None
    assert box["width"] > 200


# ===========================================================================
# 7. Chart library failure notice
# ===========================================================================


def test_chartjs_missing_shows_notice_and_keeps_summary(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.route("**/static/vendor/**", lambda route: route.abort())
    _open(page, app_server)
    expect(page.locator("#chart-notice")).to_be_visible()
    expect(page.locator("#chart-notice")).to_contain_text("Chart.js")
    expect(page.locator("#summary-card")).to_be_visible()
    expect(page.locator("#wealth-card")).to_be_hidden()
    expect(page.locator("#cohort-heatmap-card")).to_be_hidden()


def test_matrix_plugin_missing_shows_notice_and_renders_other_charts(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    def handle_matrix(route: Any) -> None:
        if "chartjs-chart-matrix" in route.request.url:
            route.fulfill(
                status=200,
                content_type="application/javascript",
                body="",
            )
        else:
            route.continue_()

    page.route("**/static/vendor/**", handle_matrix)
    _open(page, app_server)
    expect(page.locator("#chart-notice")).to_be_visible()
    expect(page.locator("#chart-notice")).to_contain_text("chartjs-chart-matrix")
    expect(page.locator("#summary-card")).to_be_visible()
    _wait_for_chart(page, "wealth-chart")
    expect(page.locator("#cohort-heatmap-card")).to_be_hidden()
    page.wait_for_timeout(500)
    assert _fake_requests(fake_service, "/cohort-grid") == []


# ===========================================================================
# 8. Stale response protection
# ===========================================================================


def test_slow_older_configuration_response_does_not_replace_newer_selection(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.add_init_script(
        """
        const originalFetch = window.fetch.bind(window);
        window.fetch = async (url, options) => {
            if (String(url).includes('/configurations/0/statistics')) {
                await new Promise(resolve => setTimeout(resolve, 1000));
            }
            return originalFetch(url, options);
        };
        """
    )
    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#p11-param-select").select_option("1")
    expect(page.locator("#summary-grid")).to_contain_text("300,000 EUR")
    page.wait_for_timeout(1500)
    expect(page.locator("#summary-grid")).to_contain_text("300,000 EUR")
    wealth = page.evaluate(
        """() => {
            const chart = Chart.getChart(document.getElementById('wealth-chart'));
            return chart.data.datasets[0].data;
        }"""
    )
    assert wealth[0] == 300000.0


# ===========================================================================
# 9. Console errors and existing P10 visualizations
# ===========================================================================


def test_no_unexpected_console_errors(page: Page, app_server: SimpleNamespace) -> None:
    errors: list[str] = []
    page.on(
        "console",
        lambda msg: errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: errors.append(str(err)))
    _open(page, app_server)
    _wait_for_chart(page, "cohort-heatmap-chart")
    page.wait_for_timeout(1000)
    unexpected = [
        error
        for error in errors
        if "favicon" not in error.lower()
        and "net::err" not in error.lower()
        and "failed to load resource" not in error.lower()
    ]
    assert unexpected == []


def test_all_cards_visible_together(page: Page, app_server: SimpleNamespace) -> None:
    _open(page, app_server)
    expect(page.locator("#summary-card")).to_be_visible()
    expect(page.locator("#wealth-card")).to_be_visible()
    expect(page.locator("#failure-card")).to_be_visible()
    expect(page.locator("#trajectory-card")).to_be_visible()
    expect(page.locator("#cohort-heatmap-card")).to_be_visible()
    expect(page.locator("#wealth-chart")).to_be_visible()
    expect(page.locator("#failure-chart")).to_be_visible()
    expect(page.locator("#trajectory-chart")).to_be_visible()
    expect(page.locator("#cohort-heatmap-chart")).to_be_visible()


# ===========================================================================
# 10. Results by the market at the start
# ===========================================================================


def _market_answer(
    cohorts: int = 2,
    changes: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    configurations: list[dict[str, Any]] = []
    for item in CONFIG_DATA:
        config = copy.deepcopy(item["config"])
        if changes and config["configuration_index"] in changes:
            config.update(changes[config["configuration_index"]])
        configurations.append(config)
    return {"complete": True, "cohorts": cohorts, "configurations": configurations}


def _answer_market_group(
    fake: FakeService,
    conditions: list[str],
    body: dict[str, Any],
    status: int = 200,
) -> None:
    fake.answer_query(
        "GET",
        f"/runs/{RUN_ID}/results",
        [("start", condition) for condition in conditions],
        body,
        status,
    )


def _market_conditions_requested(fake: FakeService) -> list[tuple[str, ...]]:
    return [
        tuple(value for key, value in request.query_items if key == "start")
        for request in fake.requests
        if request.path == f"/runs/{RUN_ID}/results"
        and any(key == "start" for key, _ in request.query_items)
    ]


def _market_rows(page: Page) -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]],
        page.locator("#market-table-wrap table tbody tr").evaluate_all(
            """(rows) => rows.map(row => {
                const header = row.querySelector('th');
                return {
                    group: header ? header.textContent : '',
                    cells: Array.from(row.children).slice(1).map(cell => cell.textContent),
                };
            })"""
        )
    )


def _wait_for_market_rows(page: Page, group: str) -> None:
    page.wait_for_function(
        """(name) => {
            const table = document.querySelector('#market-table-wrap table');
            return Boolean(table && table.textContent.includes(name));
        }""",
        arg=group,
        timeout=15000,
    )


def test_market_groupings_request_exact_conditions(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    for conditions in (
        ["cape<=20"],
        ["cape>20"],
        ["cape=none"],
        ["cape<15"],
        ["cape>=15", "cape<20"],
        ["cape>=20", "cape<30"],
        ["cape>=30"],
        ["drawdown=0"],
        ["drawdown>0", "drawdown<=0.1"],
        ["drawdown>0.1", "drawdown<=0.2"],
        ["drawdown>0.2", "drawdown<=0.3"],
        ["drawdown>0.3"],
    ):
        _answer_market_group(fake_service, conditions, _market_answer())

    _open(page, app_server)
    _wait_for_selector(page)
    assert _market_conditions_requested(fake_service) == []

    select = page.locator("#market-group-select")
    select.select_option("cape-20")
    _wait_for_market_rows(page, "CAPE above 20")
    assert [row["group"] for row in _market_rows(page)] == [
        "CAPE up to 20",
        "CAPE above 20",
        "No CAPE",
        "All cohorts",
    ]

    select.select_option("cape-bands")
    _wait_for_market_rows(page, "Below 15")
    assert [row["group"] for row in _market_rows(page)] == [
        "Below 15",
        "15 to below 20",
        "20 to below 30",
        "30 and above",
        "No CAPE",
        "All cohorts",
    ]

    select.select_option("drawdown")
    _wait_for_market_rows(page, "At the peak")
    assert [row["group"] for row in _market_rows(page)] == [
        "At the peak",
        "Up to 10 % below",
        "10 to 20 % below",
        "20 to 30 % below",
        "More than 30 % below",
        "All cohorts",
    ]

    requested = _market_conditions_requested(fake_service)
    assert set(requested) == {
        ("cape<15",),
        ("cape<=20",),
        ("cape>=15", "cape<20"),
        ("cape>=20", "cape<30"),
        ("cape>=30",),
        ("cape>20",),
        ("cape=none",),
        ("drawdown=0",),
        ("drawdown>0", "drawdown<=0.1"),
        ("drawdown>0.1", "drawdown<=0.2"),
        ("drawdown>0.2", "drawdown<=0.3"),
        ("drawdown>0.3",),
    }
    assert len(requested) == len(set(requested))


def test_market_empty_group_and_hidden_no_cape_row(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _answer_market_group(fake_service, ["cape<=20"], _market_answer())
    _answer_market_group(
        fake_service,
        ["cape>20"],
        {
            "error": {
                "code": "no_matching_cohorts",
                "message": "No cohorts start in that state of the market",
            }
        },
        422,
    )
    _answer_market_group(
        fake_service,
        ["cape=none"],
        {
            "error": {
                "code": "no_matching_cohorts",
                "message": "No cohorts start in that state of the market",
            }
        },
        422,
    )

    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#market-group-select").select_option("cape-20")
    _wait_for_market_rows(page, "CAPE above 20")

    rows = _market_rows(page)
    assert [row["group"] for row in rows] == [
        "CAPE up to 20",
        "CAPE above 20",
        "All cohorts",
    ]
    empty = next(row for row in rows if row["group"] == "CAPE above 20")
    assert empty["cells"] == ["0", "-", "-", "-", "-", "-"]
    expect(page.locator("#market-error")).to_be_hidden()


def test_market_changing_configuration_uses_saved_answers(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    for conditions in (["cape<=20"], ["cape>20"], ["cape=none"]):
        _answer_market_group(fake_service, conditions, _market_answer())

    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#market-group-select").select_option("cape-20")
    _wait_for_market_rows(page, "CAPE above 20")
    requested_before = len(_market_conditions_requested(fake_service))
    before = next(row for row in _market_rows(page) if row["group"] == "CAPE up to 20")
    assert before["cells"][1] == "80.0%"

    page.locator("#p11-param-select").select_option("2")
    page.wait_for_function(
        """() => {
            const table = document.querySelector('#market-table-wrap table');
            if (!table) return false;
            const row = Array.from(table.querySelectorAll('tbody tr'))
                .find(item => item.querySelector('th').textContent === 'CAPE up to 20');
            return Boolean(row && row.children[2].textContent === '60.0%');
        }""",
        timeout=15000,
    )
    after = next(row for row in _market_rows(page) if row["group"] == "CAPE up to 20")
    assert after["cells"][1] == "60.0%"
    assert len(_market_conditions_requested(fake_service)) == requested_before


def test_market_old_run_shows_service_message(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    message = "The run was saved before the start states were kept."
    for conditions in (["cape<=20"], ["cape>20"], ["cape=none"]):
        _answer_market_group(
            fake_service,
            conditions,
            {"error": {"code": "no_start_states", "message": message}},
            409,
        )

    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#market-group-select").select_option("cape-20")
    expect(page.locator("#market-error")).to_be_visible(timeout=10000)
    expect(page.locator("#market-error")).to_have_attribute("role", "alert")
    expect(page.locator("#market-error")).to_contain_text(message)
    expect(page.locator("#market-table-wrap")).to_be_hidden()
    expect(page.locator("#summary-card")).to_be_visible()
    _wait_for_chart(page, "wealth-chart")


def test_market_late_answer_does_not_replace_later_grouping(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    for conditions in (
        ["cape<=20"],
        ["cape>20"],
        ["cape=none"],
        ["cape<15"],
        ["cape>=15", "cape<20"],
        ["cape>=20", "cape<30"],
        ["cape>=30"],
    ):
        _answer_market_group(fake_service, conditions, _market_answer())
    page.add_init_script(
        """
        const originalFetch = window.fetch.bind(window);
        window.fetch = async (url, options) => {
            const text = decodeURIComponent(String(url));
            if (text.includes('/results?') && text.includes('start=cape<=20')) {
                await new Promise(resolve => setTimeout(resolve, 1000));
            }
            return originalFetch(url, options);
        };
        """
    )
    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#market-group-select").select_option("cape-20")
    page.locator("#market-group-select").select_option("cape-bands")
    _wait_for_market_rows(page, "Below 15")
    page.wait_for_timeout(1500)
    assert [row["group"] for row in _market_rows(page)] == [
        "Below 15",
        "15 to below 20",
        "20 to below 30",
        "30 and above",
        "No CAPE",
        "All cohorts",
    ]


def test_market_table_does_not_scroll_the_page_sideways(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    for conditions in (["cape<=20"], ["cape>20"], ["cape=none"]):
        _answer_market_group(fake_service, conditions, _market_answer())
    page.set_viewport_size({"width": 400, "height": 800})
    _open(page, app_server)
    _wait_for_selector(page)
    page.locator("#market-group-select").select_option("cape-20")
    _wait_for_market_rows(page, "CAPE above 20")
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
