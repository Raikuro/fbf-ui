"""Playwright browser tests for chart and run-package exports."""

from __future__ import annotations

import base64
import contextlib
import csv
import io
import json
import socket
import threading
import urllib.request
import zipfile
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, Route, expect, sync_playwright
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

APP_HOST = "127.0.0.1"
RUN_A = "11111111-1111-4111-8111-111111111111"
RUN_B = "22222222-2222-4222-8222-222222222222"
RUN_IDS = (RUN_A, RUN_B)
RUN_NAME = '=Café, "one"'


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

    def run() -> None:
        with contextlib.suppress(Exception):
            server.run()

    thread = threading.Thread(target=run, daemon=True)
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
        pytest.fail("Server failed to start")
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


def _run(run_id: str = RUN_A, **changes: Any) -> dict[str, Any]:
    return {
        "uuid": run_id,
        "study_name": RUN_NAME if run_id == RUN_A else "Second study",
        "state": "completed",
        "units": 16,
        "batches_total": 8,
        "batches_completed": 8,
        "progress_percentage": 100.0,
        "definition_hash": ("d" if run_id == RUN_A else "a") * 64,
        "data_hash": ("e" if run_id == RUN_A else "b") * 64,
        "core_version": "0.1.0.dev0",
        "created_at": "2026-12-29T10:00:00+00:00",
        "started_at": "2026-12-29T10:00:01+00:00",
        "finished_at": "2026-12-29T10:01:00+00:00",
        "error": None,
    } | changes


def _configuration(index: int, run_id: str = RUN_A) -> dict[str, Any]:
    allocation = "0.3" if index < 4 else "0.7"
    rate = "0.03" if index % 4 < 2 else "0.05"
    horizon = 20 if index % 2 == 0 else 30
    count = 5 if horizon == 20 else 3
    outcomes: list[dict[str, Any]] = []
    for cohort in range(count):
        failed = cohort == 0 or (rate == "0.05" and cohort == 1)
        wealth = 200_000 + index * 25_000 + cohort * 100_000
        outcomes.append(
            {
                "configuration_index": index,
                "cohort_index": cohort,
                "cohort_date": f"2000-{cohort + 1:02d}-01",
                "success": not failed,
                "failure_month": 120 + cohort * 12 if failed else None,
                "failure_state": "depleted" if failed else None,
                "final_wealth": str(wealth),
                "max_drawdown": 0.1 + cohort * 0.03,
                "months_simulated": 120 + cohort if failed else horizon * 12 + 1,
            }
        )
    wealths = [int(outcome["final_wealth"]) for outcome in outcomes]
    return {
        "configuration_index": index,
        "parameters": {
            "equity_allocation": allocation,
            "withdrawal_rate": rate,
            "horizon_years": str(horizon),
            "inflation": "0.02",
        },
        "simulations": count,
        "successes": sum(outcome["success"] for outcome in outcomes),
        "lowest_final_wealth": str(min(wealths)),
        "median_final_wealth": str(sorted(wealths)[len(wealths) // 2]),
        "highest_final_wealth": str(max(wealths)),
        "mean_final_wealth": str(sum(wealths) // len(wealths)),
        "worst_drawdown": max(outcome["max_drawdown"] for outcome in outcomes),
        "mean_max_drawdown": sum(outcome["max_drawdown"] for outcome in outcomes) / count,
        "currency": "EUR",
        "_outcomes": outcomes,
        "_run": run_id,
    }


CONFIGS = [_configuration(index) for index in range(8)]


def _trajectory(index: int, outcome: dict[str, Any]) -> dict[str, Any]:
    cohort = outcome["cohort_index"]
    months = [
        {
            "date": f"2000-{month + 1:02d}-15",
            "wealth": str(101_000 + index * 10_000 + cohort * 1_000 + month * 100),
        }
        for month in range(4 + cohort)
    ]
    return {
        "configuration_index": index,
        "first_cohort": cohort,
        "cohorts": [
            {
                "cohort_index": cohort,
                "cohort_date": outcome["cohort_date"],
                "outcome": {
                    key: value
                    for key, value in outcome.items()
                    if key != "cohort_date"
                },
                "months": months,
            }
        ],
    }


_STUDY: dict[str, Any] = {
    "metadata": {"name": "Export browser test", "description": "", "version": "1"},
    "cohorts": {"horizon_years": [30]},
    "allocation_policy": {"type": "ConstantAllocationPolicy", "equity_allocation": ["0.6"]},
    "withdrawal_policy": {"type": "FixedRealWithdrawalPolicy", "withdrawal_rate": ["0.04"]},
}


def _definition() -> dict[str, Any]:
    return {
        "config": {"name": "Export browser test"},
        "format_version": 1,
        "initial_wealth": {"amount": "1000000", "currency": "EUR"},
    }


def _install_results(fake: FakeService, run_id: str = RUN_A) -> None:
    run = _run(run_id)
    configurations = [item for item in CONFIGS if item["_run"] == run_id]
    if run_id == RUN_B:
        configurations = [_configuration(index, run_id) for index in range(8)]
    public_configs = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in configurations
    ]
    fake.answer("GET", f"/runs/{run_id}", run)
    fake.answer("GET", f"/runs/{run_id}/results", {
        "complete": True,
        "cohorts": public_configs[0]["simulations"],
        "configurations": public_configs,
    })
    fake.answer("GET", f"/runs/{run_id}/definition", {"initial_wealth": "1000000"})
    all_outcomes = [outcome for item in configurations for outcome in item["_outcomes"]]
    fake.answer("GET", f"/runs/{run_id}/outcomes", {
        "complete": True,
        "outcomes": all_outcomes,
        "next": None,
    })
    for item in configurations:
        index = item["configuration_index"]
        fake.answer_query(
            "GET",
            f"/runs/{run_id}/outcomes",
            {"configuration_index": str(index), "limit": "10000"},
            {"complete": True, "outcomes": item["_outcomes"], "next": None},
        )
        for outcome in item["_outcomes"]:
            fake.answer_query(
                "GET",
                f"/runs/{run_id}/trajectories",
                {
                    "configuration_index": str(index),
                    "first_cohort": str(outcome["cohort_index"]),
                    "cohorts": "1",
                },
                _trajectory_for_run(run_id, index, outcome),
            )


def _trajectory_for_run(
    run_id: str, index: int, outcome: dict[str, Any]
) -> dict[str, Any]:
    answer = _trajectory(index, outcome)
    if run_id == RUN_B:
        answer["cohorts"][0]["months"] = [
            month | {"wealth": str(int(month["wealth"]) + 50_000)}
            for month in answer["cohorts"][0]["months"]
        ]
    return answer


def _install_comparison(fake: FakeService) -> None:
    for run_id in RUN_IDS:
        _install_results(fake, run_id)
    fake.answer("GET", "/runs", {
        "runs": [_run(RUN_A), _run(RUN_B)],
        "next": None,
    })
    for run_id in RUN_IDS:
        fake.answers[("GET", f"/runs/{run_id}/definition")] = [
            (200, {
                "config": {"expense_ratio": "0.01", "name": run_id},
                "initial_wealth": {"amount": "1000000", "currency": "EUR"},
            })
        ]


@pytest.fixture(autouse=True)
def reset_fake(fake_service: FakeService) -> None:
    fake_service.answers.clear()
    fake_service.query_answers.clear()
    fake_service.requests.clear()
    fake_service.headers.clear()
    _install_comparison(fake_service)


def _wait_chart(page: Page, canvas_id: str) -> None:
    page.wait_for_function(
        """id => {
            const canvas = document.getElementById(id);
            return Boolean(canvas && window.Chart && Chart.getChart(canvas));
        }""",
        arg=canvas_id,
        timeout=20000,
    )


def _open_results(page: Page, app_server: SimpleNamespace, run_id: str = RUN_A) -> None:
    page.goto(f"{app_server.url}/results/{run_id}")
    _wait_chart(page, "wealth-chart")
    _wait_chart(page, "failure-chart")


def _csv_download(page: Page, button: Any) -> tuple[str, list[list[str]]]:
    with page.expect_download() as pending:
        button.click()
    download = pending.value
    path = download.path()
    assert path is not None
    with Path(path).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    return download.suggested_filename, rows


def _identity_row(
    run_id: str = RUN_A,
    configuration: int | None = 0,
    label: str | None = None,
    page: Page | None = None,
) -> list[str]:
    row = [run_id, "" if configuration is None else str(configuration)]
    row.extend([
        RUN_NAME if run_id == RUN_A else "Second study",
        "0.1.0.dev0",
        str(page.locator("body").get_attribute("data-ui-version")) if page else "",
        ("d" if run_id == RUN_A else "a") * 64,
        ("e" if run_id == RUN_A else "b") * 64,
    ])
    if label is not None:
        row.insert(0, label)
    return row


_PACKAGE_SUMMARY = b"configuration_index,successes\n0,1\n"
_PACKAGE_OUTCOMES = b"configuration_index,success\n0,true\n"


def _run_package_answers(fake: FakeService) -> None:
    run = _run()
    outcome = {
        "configuration_index": 0,
        "cohort_index": 0,
        "cohort_date": "2000-01-01",
        "success": True,
        "failure_month": None,
        "failure_state": None,
        "final_wealth": "1000000",
        "max_drawdown": 0.1,
        "months_simulated": 361,
    }
    config = {
        "configuration_index": 0,
        "parameters": {"equity_allocation": "0.6"},
        "simulations": 1,
        "successes": 1,
        "lowest_final_wealth": "1000000",
        "median_final_wealth": "1000000",
        "highest_final_wealth": "1000000",
        "mean_final_wealth": "1000000",
        "worst_drawdown": 0.1,
        "mean_max_drawdown": 0.1,
        "currency": "EUR",
    }
    fake.answers[("GET", f"/runs/{RUN_A}")] = [(200, run)]
    fake.answers[("GET", f"/runs/{RUN_A}/results")] = [(
        200, {"complete": True, "cohorts": 2, "configurations": [config]},
    )]
    fake.answers[("GET", f"/runs/{RUN_A}/definition")] = [(200, _definition())]
    fake.answers[("GET", f"/runs/{RUN_A}/study")] = [
        (200, {"study": _STUDY, "initial_wealth": "1000000"})
    ]
    # Not the hash of the run, so the package has the definition too.
    fake.answers[("POST", "/definitions")] = [(200, {"definition_hash": "0" * 64})]
    fake.answers[("GET", f"/runs/{RUN_A}/outcomes")] = [(
        200, {"complete": True, "outcomes": [outcome], "next": None},
    )]
    fake.answers[("GET", f"/runs/{RUN_A}/summary.csv")] = [(200, _PACKAGE_SUMMARY)]
    fake.answers[("GET", f"/runs/{RUN_A}/outcomes.csv")] = [(200, _PACKAGE_OUTCOMES)]


def test_wealth_chart_csv_and_filename(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    button = page.locator("#wealth-card .export-actions button").nth(1)
    filename, rows = _csv_download(page, button)

    assert filename == "terminal-wealth_11111111_c0.csv"
    assert rows == [
        [
            "statistic", "final_wealth", "currency", "run", "configuration_index",
            "study_name", "core_version", "ui_version", "definition_hash", "data_hash",
        ],
        ["Min", "200000", "EUR", *_identity_row(page=page)],
        ["P10", "240000", "EUR", *_identity_row(page=page)],
        ["P25", "300000", "EUR", *_identity_row(page=page)],
        ["Median", "400000", "EUR", *_identity_row(page=page)],
        ["P75", "500000", "EUR", *_identity_row(page=page)],
        ["P90", "560000", "EUR", *_identity_row(page=page)],
        ["Max", "600000", "EUR", *_identity_row(page=page)],
    ]


def test_failure_chart_csv_with_and_without_failures(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _open_results(page, app_server)
    button = page.locator("#failure-card .export-actions button").nth(1)
    _, rows = _csv_download(page, button)
    assert rows == [
        ["failure_month", "cohorts", "run", "configuration_index", "study_name",
         "core_version", "ui_version", "definition_hash", "data_hash"],
        ["120", "1", *_identity_row(page=page)],
    ]

    successful = [
        outcome | {"success": True, "failure_month": None, "failure_state": None}
        for outcome in CONFIGS[0]["_outcomes"]
    ]
    fake_service.query_answers[(
        "GET",
        f"/runs/{RUN_A}/outcomes",
        (("configuration_index", "0"), ("limit", "10000")),
    )] = [(200, {"complete": True, "outcomes": successful, "next": None})]
    page.reload()
    _wait_chart(page, "failure-chart")
    _, no_failures = _csv_download(page, button)
    assert no_failures == [
        ["failure_month", "cohorts", "run", "configuration_index", "study_name",
         "core_version", "ui_version", "definition_hash", "data_hash"],
    ]


def test_trajectory_csv_includes_cohorts_and_added_start_month(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    page.locator("#trajectory-start-month").select_option("1")
    page.wait_for_function(
        """() => {
            const chart = Chart.getChart(document.getElementById('trajectory-chart'));
            return chart && chart.data.datasets.some(d => d.label === 'Start month, 2000-02');
        }""",
        timeout=20000,
    )
    _, rows = _csv_download(
        page, page.locator("#trajectory-card .export-actions button").nth(1)
    )
    identity = _identity_row(page=page)
    expected = [[
        "cohort", "cohort_date", "month", "date", "wealth", "currency",
        "run", "configuration_index", "study_name", "core_version", "ui_version",
        "definition_hash", "data_hash",
    ]]
    for cohort, role in ((0, "Lowest"), (2, "Median"), (4, "Highest"), (1, "Start month")):
        for month in range(4 + cohort):
            expected.append([
                role,
                f"2000-{cohort + 1:02d}-01",
                str(month),
                f"2000-{month + 1:02d}-15",
                str(101_000 + cohort * 1_000 + month * 100),
                "EUR",
                *identity,
            ])
    assert len(rows) == 1 + 4 + 6 + 8 + 5
    assert rows == expected


def test_heatmap_csv_contains_success_failure_and_only_known_cells(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    page.wait_for_function(
        "document.querySelector('#cohort-heatmap-card .export-actions') !== null"
    )
    _, rows = _csv_download(
        page, page.locator("#cohort-heatmap-card .export-actions button").nth(1)
    )
    identity = _identity_row(configuration=None, page=page)
    expected = [[
        "cohort_date", "horizon_years", "success", "failure_month", "final_wealth",
        "currency", "equity_allocation", "withdrawal_rate", "inflation",
        "run", "configuration_index", "study_name", "core_version", "ui_version",
        "definition_hash", "data_hash",
    ]]
    for horizon, count, index in ((20, 5, 0), (30, 3, 1)):
        for cohort in range(count):
            failed = cohort == 0
            wealth = 200_000 + index * 25_000 + cohort * 100_000
            expected.append([
                f"2000-{cohort + 1:02d}-01",
                str(horizon),
                "false" if failed else "true",
                str(120 + cohort * 12) if failed else "",
                str(wealth),
                "EUR",
                "0.3",
                "0.03",
                "0.02",
                *identity,
            ])
    assert len(rows) == 1 + 5 + 3
    assert rows == expected


def test_png_has_card_background_and_footer_text(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    canvas = page.locator("#wealth-chart")
    canvas_dimensions = canvas.evaluate("(element) => [element.width, element.height]")
    card_style = canvas.evaluate(
        "element => getComputedStyle(element.closest('.card')).backgroundColor"
    )
    with page.expect_download() as pending:
        page.locator("#wealth-card .export-actions button").nth(0).click()
    download = pending.value
    path = download.path()
    assert path is not None
    encoded = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    image = page.evaluate(
        """async ({encoded, dimensions, background}) => {
            const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
            const bitmap = await createImageBitmap(new Blob([bytes], {type: 'image/png'}));
            const canvas = document.createElement('canvas');
            canvas.width = bitmap.width;
            canvas.height = bitmap.height;
            const context = canvas.getContext('2d', {willReadFrequently: true});
            context.drawImage(bitmap, 0, 0);
            const corner = Array.from(context.getImageData(0, 0, 1, 1).data);
            const expected = background.match(/[\\d.]+/g).map(Number).slice(0, 3);
            const bottom = context.getImageData(
                // Less than the footer, so that the labels of the chart are not in it.
                0, bitmap.height - 40, bitmap.width, 40
            ).data;
            let nonBackground = 0;
            for (let index = 0; index < bottom.length; index += 4) {
                if (bottom[index] !== expected[0] ||
                    bottom[index + 1] !== expected[1] ||
                    bottom[index + 2] !== expected[2]) nonBackground += 1;
            }
            return {
                width: bitmap.width,
                height: bitmap.height,
                corner,
                background: expected,
                larger: bitmap.width * bitmap.height > dimensions[0] * dimensions[1],
                footerPixels: nonBackground,
            };
        }""",
        {"encoded": encoded, "dimensions": canvas_dimensions, "background": card_style},
    )

    assert image["larger"]
    assert image["corner"] == [*image["background"], 255]
    assert image["footerPixels"] > 0


def test_csv_uses_chart_selection_at_click(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    held: list[Route] = []
    released = False
    endpoint = f"**/api/v1/runs/{RUN_A}"

    def hold(route: Route) -> None:
        if not held:
            held.append(route)
        else:
            route.continue_()

    page.route(endpoint, hold)
    button = page.locator("#wealth-card .export-actions button").nth(1)
    try:
        with page.expect_download() as pending:
            button.click()
            expect(button).to_be_disabled()
            page.locator("#p11-param-select").select_option("2")
            expect(page.locator("#p11-param-select")).to_have_value("2")
            page.wait_for_function(
                """() => {
                    const chart = Chart.getChart(document.getElementById('wealth-chart'));
                    return chart && chart.data.datasets[0].data[0] === 250000;
                }""",
                timeout=20000,
            )
            assert held
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_run()),
            )
            released = True
    finally:
        if not released and held:
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_run()),
            )
        page.unroute(endpoint, hold)
    download = pending.value
    path = download.path()
    assert path is not None
    with Path(path).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))

    assert rows[1] == ["Min", "200000", "EUR", *_identity_row(page=page)]
    assert all(row[4] == "0" for row in rows[1:])


def test_failed_run_lookup_recovers_for_retry(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    endpoint = f"**/api/v1/runs/{RUN_A}"
    failures = 0
    downloads: list[Any] = []
    page.on("download", lambda download: downloads.append(download))

    def fail_once(route: Route) -> None:
        nonlocal failures
        failures += 1
        if failures == 1:
            route.abort()
        else:
            route.continue_()

    page.route(endpoint, fail_once)
    buttons = page.locator("#wealth-card .export-actions button")
    buttons.nth(1).click()
    expect(page.locator("#wealth-card .error-box")).to_be_visible()
    expect(page.locator("#wealth-card .error-box")).to_contain_text(
        "The UI server does not answer."
    )
    expect(buttons.nth(0)).to_be_enabled()
    expect(buttons.nth(1)).to_be_enabled()
    assert downloads == []

    with page.expect_download() as pending:
        buttons.nth(1).click()
    assert pending.value.suggested_filename == "terminal-wealth_11111111_c0.csv"
    assert failures == 2


def test_exports_remain_available_without_chartjs(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _run_package_answers(fake_service)
    page.route("**/static/vendor/**", lambda route: route.abort())
    page.goto(f"{app_server.url}/results/{RUN_A}")
    expect(page.locator("#wealth-chart")).to_be_hidden()
    expect(page.locator("#wealth-card .export-actions")).to_be_hidden()
    package_button = page.locator("#export-package-btn")
    expect(package_button).to_be_visible()

    with page.expect_download() as pending:
        package_button.click()
    assert pending.value.suggested_filename == f"run-{RUN_A}.zip"


def test_package_button_only_appears_for_completed_runs(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    run_path = f"/runs/{RUN_A}"
    for state in ("running", "failed", "completed"):
        fake_service.answers[("GET", run_path)] = [(200, _run(state=state))]
        page.goto(f"{app_server.url}/runs/{RUN_A}")
        if state == "completed":
            expect(page.locator("#export-package-btn")).to_be_visible()
            expect(page.locator("#export-package-help")).to_be_visible()
        else:
            expect(page.locator("#export-package-btn")).to_be_hidden()
            expect(page.locator("#export-package-help")).to_be_hidden()


def test_package_download_matches_service_data(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _run_package_answers(fake_service)
    page.goto(f"{app_server.url}/runs/{RUN_A}")
    button = page.locator("#export-package-btn")
    expect(button).to_be_visible()
    with page.expect_download() as pending:
        button.click()
    download = pending.value
    path = download.path()
    assert path is not None
    downloaded = Path(path).read_bytes()
    assert download.suggested_filename == f"run-{RUN_A}.zip"
    assert downloaded.startswith(b"PK\x03\x04")
    assert {
        request.path for request in fake_service.requests
    } >= {
        f"/runs/{RUN_A}",
        f"/runs/{RUN_A}/study",
        "/definitions",
        f"/runs/{RUN_A}/definition",
        f"/runs/{RUN_A}/summary.csv",
        f"/runs/{RUN_A}/outcomes.csv",
    }
    with zipfile.ZipFile(io.BytesIO(downloaded)) as archive:
        assert archive.namelist() == [
            "study.yaml", "definition.json", "summary.csv", "outcomes.csv",
            "manifest.json",
        ]
        assert archive.read("definition.json") == json.dumps(
            _definition(), sort_keys=True, indent=2
        ).encode()
        assert archive.read("summary.csv") == _PACKAGE_SUMMARY
        assert archive.read("outcomes.csv") == _PACKAGE_OUTCOMES


def test_package_service_failure_keeps_run_page(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    run_path = f"/runs/{RUN_A}"
    fake_service.answers[("GET", run_path)] = [
        (200, _run()),
        (200, None),
    ]
    page.goto(f"{app_server.url}/runs/{RUN_A}")
    expect(page.locator("#export-package-btn")).to_be_visible()
    original_url = page.url
    page.locator("#export-package-btn").click()
    error = page.locator("#export-package-error")
    expect(error).to_contain_text("fbf-api does not answer", timeout=10000)
    expect(page).to_have_url(original_url)
    expect(page.locator("#export-package-btn")).to_be_enabled()


def test_package_refused_after_the_check_keeps_the_page(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{RUN_A}/study")] = []
    fake_service.refuse("GET", f"/runs/{RUN_A}/study", 503, "The database does not answer.")
    page.goto(f"{app_server.url}/runs/{RUN_A}")
    page.locator("#export-package-btn").click()
    expect(page.locator("#export-package-error")).to_have_text("The database does not answer.")
    expect(page).to_have_url(f"{app_server.url}/runs/{RUN_A}")


def _install_optimize(fake: FakeService) -> None:
    run = _run()
    run["units"] = 18
    fake.answers[("GET", f"/runs/{RUN_A}")] = [(200, run)]
    fake.answers[("GET", f"/runs/{RUN_A}/definition")] = [
        (200, {"initial_wealth": "1000000"})
    ]
    configurations = []
    for rate_index, rate in enumerate(("0.03", "0.04", "0.05")):
        for target in (0, 1):
            index = rate_index * 2 + target
            successes = (rate_index + target + 1) % 4
            configurations.append({
                "configuration_index": index,
                "parameters": {
                    "equity_allocation": "1",
                    "horizon_years": "30",
                    "withdrawal_rate": rate,
                    "final_value_target": str(target),
                },
                "simulations": 3,
                "successes": successes,
                "lowest_final_wealth": str(100_000 + index * 1_000),
                "median_final_wealth": str(200_000 + index * 1_000),
                "highest_final_wealth": str(300_000 + index * 1_000),
                "mean_final_wealth": str(200_000 + index * 1_000),
                "worst_drawdown": 0.35,
                "mean_max_drawdown": 0.2,
                "currency": "EUR",
            })
            outcomes = [
                {
                    "configuration_index": index,
                    "cohort_index": cohort,
                    "cohort_date": f"2000-{cohort + 1:02d}-01",
                    "success": cohort < successes,
                    "failure_month": None if cohort < successes else 120 + cohort,
                    "failure_state": None if cohort < successes else "depleted",
                    "final_wealth": str(111_000 + index * 1_000 + cohort * 100),
                    "max_drawdown": 0.1,
                    "months_simulated": 361,
                }
                for cohort in range(3)
            ]
            fake.query_answers[(
                "GET",
                f"/runs/{RUN_A}/outcomes",
                (("configuration_index", str(index)), ("limit", "10000")),
            )] = [(200, {"complete": True, "outcomes": outcomes, "next": None})]
    fake.answers[("GET", f"/runs/{RUN_A}/results")] = [(
        200, {
            "complete": True,
            "cohorts": configurations[0]["simulations"],
            "configurations": configurations,
        },
    )]
    fake.answer_query("GET", f"/runs/{RUN_A}/highest-rates", {"target": "0.95"}, {
        "target": "0.95",
        "rates": [
            {
                "parameters": {"final_value_target": "0"},
                "withdrawal_rate": "0.04",
                "next_rate": "0.05",
                "configuration_index": 2,
                "simulations": 3,
                "successes": 3,
            },
            {
                "parameters": {"final_value_target": "1"},
                "withdrawal_rate": "0.03",
                "next_rate": "0.04",
                "configuration_index": 1,
                "simulations": 3,
                "successes": 3,
            },
        ],
    })


def test_optimization_curve_and_histogram_csv_rows(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    _install_optimize(fake_service)
    page.route(
        f"**/api/v1/optimize/{RUN_A}/distribution**",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "withdrawal_rate": 0.04,
                "total_cohorts": 8,
                "depletion_probability": 0.5,
                "preservation_probability": 0.75,
                "percentiles": {"p10": 123_456, "p50": 234_567, "p90": 345_678},
                "bins": [
                    {"label": "0–100", "lower": 0, "upper": 100, "count": 2, "share": 0.25},
                    {"label": "100–200", "lower": 100, "upper": 200, "count": 6, "share": 0.75},
                ],
            }),
        ),
    )
    page.goto(f"{app_server.url}/optimize?run={RUN_A}&target=0.95")
    page.wait_for_function(
        """() => Chart.getChart(document.getElementById('swr-histogram-chart')) &&
            document.querySelector('#swr-rate-select').value === '0.04'""",
        timeout=20000,
    )
    _, curve_rows = _csv_download(
        page, page.locator(".export-actions").nth(0).locator("button").nth(1)
    )
    identity = _identity_row(configuration=None, page=page)
    assert curve_rows == [
        ["withdrawal_rate", "cohorts", "not_depleted", "not_depleted_rate",
         "preserved", "preserved_rate", "equity_allocation", "horizon_years", "run",
         "configuration_index", "study_name", "core_version", "ui_version",
         "definition_hash", "data_hash"],
        ["0.03", "3", "1", "0.3333333333333333", "2", "0.6666666666666666",
         "1", "30", *identity],
        ["0.04", "3", "2", "0.6666666666666666", "3", "1",
         "1", "30", *identity],
        ["0.05", "3", "3", "1", "0", "0", "1", "30", *identity],
    ]

    _, histogram_rows = _csv_download(
        page, page.locator(".export-actions").nth(1).locator("button").nth(1)
    )
    assert histogram_rows == [
        ["withdrawal_rate", "bin", "cohorts", "share", "equity_allocation", "horizon_years", "run",
         "configuration_index", "study_name", "core_version", "ui_version",
         "definition_hash", "data_hash"],
        ["0.04", "0–100", "2", "0.25", "1", "30", *identity],
        ["0.04", "100–200", "6", "0.75", "1", "30", *identity],
    ]


def _compare_url(app_server: SimpleNamespace, *selection: tuple[str, int]) -> str:
    query = "&".join(f"c={run}%3A{index}" for run, index in selection)
    return f"{app_server.url}/compare?{query}"


def test_compare_curve_and_trajectory_csv_identify_each_run(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_compare_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    expect(page.locator("#trajectory-card")).to_be_visible(timeout=20000)
    expect(page.locator("#trajectory-loading")).to_be_hidden(timeout=20000)
    page.wait_for_function(
        """() => {
            const canvas = document.querySelector('#curve-chart');
            return Boolean(canvas && window.Chart && Chart.getChart(canvas));
        }""",
        timeout=20000,
    )
    _, curve_rows = _csv_download(
        page, page.locator("#curve-card .export-actions button").nth(1)
    )
    identity_a = _identity_row(configuration=None, page=page)
    assert curve_rows == [
        [
            "withdrawal_rate", "equity_allocation", "successes", "simulations",
            "success_rate", "horizon_years", "run", "configuration_index",
            "study_name", "core_version", "ui_version", "definition_hash", "data_hash",
        ],
        ["0.03", "0.3", "4", "5", "0.8", "20", *identity_a],
        ["0.05", "0.3", "3", "5", "0.6", "20", *identity_a],
        ["0.03", "0.7", "4", "5", "0.8", "20", *identity_a],
        ["0.05", "0.7", "3", "5", "0.6", "20", *identity_a],
    ]

    _, trajectory_rows = _csv_download(
        page, page.locator("#trajectory-card .export-actions button").nth(1)
    )
    assert trajectory_rows[0] == [
        "configuration", "start_month", "month", "date", "wealth", "currency",
        "run", "configuration_index", "study_name", "core_version", "ui_version",
        "definition_hash", "data_hash",
    ]
    identity_a_trajectory = _identity_row(RUN_A, page=page)
    identity_b = _identity_row(RUN_B, page=page)
    expected_trajectories = [trajectory_rows[0]]
    for label, identity, wealth_offset in (
        ("A", identity_a_trajectory, 0),
        ("B", identity_b, 50_000),
    ):
        for month in range(4):
            expected_trajectories.append([
                label,
                "2000-01",
                str(month),
                f"2000-{month + 1:02d}-15",
                str(101_000 + wealth_offset + month * 100),
                "EUR",
                *identity,
            ])
    assert trajectory_rows == expected_trajectories


def test_success_curve_of_another_base_names_its_run(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_compare_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    _wait_chart(page, "curve-chart")
    page.evaluate("Chart.getChart('curve-chart').ofTheFirstBase = true")
    page.locator("#curve-base-select").select_option("1")
    page.wait_for_function(
        "Chart.getChart('curve-chart') && !Chart.getChart('curve-chart').ofTheFirstBase"
    )
    filename, rows = _csv_download(
        page, page.locator("#curve-card .export-actions button").nth(1)
    )
    assert filename == "success-curve_22222222.csv"
    identity = _identity_row(RUN_B, configuration=None, page=page)
    assert [row[-7:] for row in rows[1:]] == [identity] * 4


def test_compare_trajectory_failure_exports_only_loaded_run(
    page: Page, app_server: SimpleNamespace
) -> None:
    pattern = f"**/api/v1/runs/{RUN_B}/configurations/0/trajectories/**"
    page.route(
        pattern,
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"detail": {"error": {"message": "Run B trajectory failed"}}}),
        ),
    )
    page.goto(_compare_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    expect(page.locator("#trajectory-error")).to_contain_text(
        "Run B trajectory failed", timeout=20000
    )
    expect(page.locator("#trajectory-loading")).to_be_hidden()
    _, rows = _csv_download(
        page, page.locator("#trajectory-card .export-actions button").nth(1)
    )
    assert rows[0][0:6] == [
        "configuration", "start_month", "month", "date", "wealth", "currency",
    ]
    identity = _identity_row(RUN_A, page=page)
    assert rows == [
        [
            "configuration", "start_month", "month", "date", "wealth", "currency",
            "run", "configuration_index", "study_name", "core_version", "ui_version",
            "definition_hash", "data_hash",
        ],
        *[
            [
                "A", "2000-01", str(month), f"2000-{month + 1:02d}-15",
                str(101_000 + month * 100), "EUR", *identity,
            ]
            for month in range(4)
        ],
    ]


def test_export_buttons_support_keyboard_and_restore_focus(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open_results(page, app_server)
    actions = page.locator("#wealth-card .export-actions button")
    actions.nth(0).focus()
    page.keyboard.press("Tab")
    expect(actions.nth(1)).to_be_focused()
    with page.expect_download() as pending:
        page.keyboard.press("Enter")
    assert pending.value.suggested_filename == "terminal-wealth_11111111_c0.csv"
    expect(actions.nth(1)).to_be_enabled()
    expect(actions.nth(1)).to_be_focused()


def test_export_buttons_fit_mobile_viewport(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.set_viewport_size({"width": 375, "height": 812})
    _open_results(page, app_server)
    expect(page.locator("#wealth-card .export-actions")).to_be_visible()
    expect(page.locator("#failure-card .export-actions")).to_be_visible()
    overflow = page.evaluate(
        """() => ({
            viewport: document.documentElement.clientWidth,
            page: document.documentElement.scrollWidth,
        })"""
    )
    assert overflow["page"] <= overflow["viewport"]
