"""Playwright browser tests for the strategy comparator."""

from __future__ import annotations

import contextlib
import socket
import threading
import urllib.request
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any, cast

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, Route, expect, sync_playwright
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

APP_HOST = "127.0.0.1"
RUN_A = "11111111-1111-4111-8111-111111111111"
RUN_B = "22222222-2222-4222-8222-222222222222"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((APP_HOST, 0))
        return int(sock.getsockname()[1])


def _run(uuid: str, name: str, **changes: Any) -> dict[str, Any]:
    return {
        "uuid": uuid,
        "study_name": name,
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


def _configuration(index: int, allocation: str, rate: str, horizon: int = 30) -> dict[str, Any]:
    return {
        "configuration_index": index,
        "parameters": {
            "equity_allocation": allocation,
            "withdrawal_rate": rate,
            "horizon_years": horizon,
        },
        "simulations": 100,
        "successes": 80 - index * 5,
        "lowest_final_wealth": str(100000 + index * 10000),
        "median_final_wealth": str(500000 + index * 10000),
        "highest_final_wealth": str(1000000 + index * 10000),
        "mean_final_wealth": str(550000 + index * 10000),
        "worst_drawdown": 0.35,
        "mean_max_drawdown": 0.20,
        "currency": "EUR",
    }


def _results(configurations: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "complete": True,
        "cohorts": configurations[0]["simulations"],
        "configurations": configurations,
    }


def _outcomes(index: int, count: int = 3) -> list[dict[str, Any]]:
    answer = []
    for cohort in range(count):
        month = f"1966-{cohort + 1:02d}"
        answer.append({
            "configuration_index": index,
            "cohort_index": cohort,
            "cohort_date": f"{month}-01",
            "success": not (index == 1 and cohort == 1),
            "failure_month": None if index != 1 or cohort != 1 else 120,
            "failure_state": None if index != 1 or cohort != 1 else "depleted",
            "final_wealth": "1000000" if index != 1 or cohort != 1 else "0",
            "max_drawdown": 0.1,
            "months_simulated": 361,
        })
    return answer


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
    url = f"{APP_HOST}:{port}"
    server = uvicorn.Server(uvicorn.Config(
        create_app(Settings(api_url=fake_service.url)),
        host=APP_HOST, port=port, log_level="error", access_log=False,
    ))

    def run() -> None:
        with contextlib.suppress(Exception):
            server.run()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://{url}/api/v1/health", timeout=1)
            break
        except Exception:
            threading.Event().wait(0.25)
    else:
        pytest.fail("Server failed to start")
    try:
        yield SimpleNamespace(url=f"http://{url}")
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


def _install(fake: FakeService) -> None:
    configs_a = [
        _configuration(0, "0.6", "0.04"),
        _configuration(1, "0.6", "0.05"),
        _configuration(2, "0.8", "0.04"),
        _configuration(3, "0.8", "0.05"),
        _configuration(4, "1.0", "0.04"),
        _configuration(5, "1.0", "0.05"),
    ]
    configs_b = [
        _configuration(0, "0.6", "0.04", 30),
        _configuration(1, "0.7", "0.05", 30),
    ]
    fake.answer("GET", "/runs", {"runs": [
        _run(RUN_A, "Run A"), _run(RUN_B, "Run B"),
    ], "next": None})
    for uuid, name in ((RUN_A, "Run A"), (RUN_B, "Run B")):
        fake.answer("GET", f"/runs/{uuid}", _run(uuid, name))
        fake.answer("GET", f"/runs/{uuid}/results",
                    _results(configs_a if uuid == RUN_A else configs_b))
        fake.answer("GET", f"/runs/{uuid}/definition", {
            "config": {"expense_ratio": "0.01", "name": name},
            "initial_wealth": {"amount": "1000000", "currency": "EUR"},
        })
    for uuid, configs in ((RUN_A, configs_a), (RUN_B, configs_b)):
        for config in configs:
            index = config["configuration_index"]
            outcomes = _outcomes(index)
            if uuid == RUN_B:  # it starts a month later, so each month has another index
                outcomes = [
                    item | {"cohort_index": item["cohort_index"] - 1} for item in outcomes[1:]
                ]
            fake.answer_query("GET", f"/runs/{uuid}/outcomes",
                {"configuration_index": str(index), "limit": "10000"},
                {"complete": True, "outcomes": outcomes, "next": None})
            for cohort in range(3):
                cohort_answer = {
                    "configuration_index": index,
                    "first_cohort": cohort,
                    "cohorts": [{
                        "cohort_index": cohort,
                        "cohort_date": f"1966-{cohort + 1:02d}-01",
                        "outcome": {
                            "configuration_index": index,
                            "cohort_index": cohort,
                            "success": True,
                            "failure_month": None,
                            "failure_state": None,
                            "final_wealth": "1000000",
                            "max_drawdown": 0.1,
                            "months_simulated": 361,
                        },
                        "months": [{"date": "1966-01-01", "wealth": "1000000"}],
                    }],
                }
                fake.answer_query("GET", f"/runs/{uuid}/trajectories",
                    {
                        "configuration_index": str(index),
                        "first_cohort": str(cohort),
                        "cohorts": "1",
                    },
                    cohort_answer)


@pytest.fixture(autouse=True)
def reset_fake(fake_service: FakeService) -> None:
    fake_service.answers.clear()
    fake_service.query_answers.clear()
    fake_service.requests.clear()
    fake_service.headers.clear()
    _install(fake_service)


def _wait_complete(page: Page) -> None:
    """Wait for the last contents of the page: the picker, the curve, and the trajectories."""
    expect(page.locator("#compare-config-select")).to_be_enabled()
    expect(page.locator("#curve-details")).to_be_visible()
    expect(page.locator("#trajectory-card")).to_be_visible()
    expect(page.locator("#trajectory-loading")).to_be_hidden()


def _url(app_server: SimpleNamespace, *selection: tuple[str, int]) -> str:
    query = "&".join(f"c={run}%3A{index}" for run, index in selection)
    return f"{app_server.url}/compare?{query}"


def _column(page: Page, position: int) -> list[str]:
    """Return the cells of one configuration in the table of figures."""
    rows = page.locator("#figures-table-wrap tbody tr").all()
    return [row.locator("td").nth(position).inner_text() for row in rows]


def _datasets(page: Page, canvas_id: str) -> list[dict[str, Any]]:
    page.wait_for_function(
        """id => {
            const canvas = document.getElementById(id);
            return canvas && window.Chart && window.Chart.getChart(canvas);
        }""",
        arg=canvas_id, timeout=20000,
    )
    result: Any = page.evaluate(
        """id => window.Chart.getChart(document.getElementById(id)).data.datasets.map(d => ({
            label: d.label, data: d.data
        }))""",
        canvas_id,
    )
    return cast(list[dict[str, Any]], result)


def test_configurations_are_added_with_the_keyboard(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(f"{app_server.url}/compare")
    expect(page.locator("#compare-add")).to_be_enabled()
    expect(page.locator("#compare-empty")).to_have_text("Choose at least two configurations.")
    page.locator("#compare-add").focus()
    page.keyboard.press("Enter")
    # Add is now disabled, because this configuration is already chosen.
    expect(page.locator("#compare-config-select")).to_be_focused()
    expect(page).to_have_url(_url(app_server, (RUN_A, 0)))
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page).to_have_url(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    _wait_complete(page)
    assert page.locator(".compare-letter").all_inner_texts() == ["A", "B"]
    assert _column(page, 1) == [
        "0.05",
        "100",
        "75.0%",
        "110,000 EUR",
        "510,000 EUR",
        "560,000 EUR",
        "1,010,000 EUR",
        "-35.00%",
        "-20.00%",
    ]


def test_the_url_gives_the_comparison_and_back_the_one_before(
    page: Page, app_server: SimpleNamespace
) -> None:
    url = _url(app_server, (RUN_A, 1), (RUN_B, 0))
    page.goto(url)
    _wait_complete(page)
    before = _column(page, 0), _column(page, 1)
    page.reload()
    _wait_complete(page)
    assert (_column(page, 0), _column(page, 1)) == before
    page.locator(".compare-remove").nth(1).click()
    expect(page).to_have_url(_url(app_server, (RUN_A, 1)))
    expect(page.locator("#figures-card")).to_be_hidden()
    page.go_back()
    expect(page).to_have_url(url)
    _wait_complete(page)
    assert (_column(page, 0), _column(page, 1)) == before


def test_remove_keeps_the_focus_and_hides_the_comparison_of_one(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1), (RUN_A, 2)))
    _wait_complete(page)
    remove = page.locator(".compare-remove")
    remove.nth(1).press("Enter")
    expect(page).to_have_url(_url(app_server, (RUN_A, 0), (RUN_A, 2)))
    _wait_complete(page)  # the list is drawn again when the answer arrives
    expect(remove.nth(1)).to_be_focused()
    assert page.locator(".compare-letter").all_inner_texts() == ["A", "B"]
    assert _column(page, 1)[0] == "0.8"

    remove.nth(1).press("Enter")
    for card in ("figures", "curve", "start-months", "trajectory"):
        expect(page.locator(f"#{card}-card")).to_be_hidden()
    expect(page.locator(".compare-config-meta")).to_contain_text("withdrawal_rate: 0.04")
    expect(remove).to_be_focused()
    remove.press("Enter")
    expect(page.locator("#compare-run-select")).to_be_focused()
    expect(page).to_have_url(f"{app_server.url}/compare")


def test_six_is_the_limit_and_a_configuration_is_not_repeated(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_url(app_server, *((RUN_A, index) for index in range(5))))
    _wait_complete(page)
    add = page.locator("#compare-add")
    page.locator("#compare-config-select").select_option("4")
    expect(add).to_be_disabled()
    expect(page.locator("#compare-picker-limit")).to_be_hidden()
    page.locator("#compare-run-select").select_option(RUN_B)
    expect(add).to_be_enabled()
    add.click()
    _wait_complete(page)
    expect(page.locator(".compare-remove")).to_have_count(6)
    page.locator("#compare-config-select").select_option("1")
    expect(add).to_be_disabled()
    expect(page.locator("#compare-picker-limit")).to_have_text("Six configurations is the limit.")


def test_success_rate_rounds_three_of_two_thousand_half_up(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    configs = [
        _configuration(0, "0.6", "0.04") | {"simulations": 2000, "successes": 3},
        _configuration(1, "0.6", "0.05"),
        _configuration(2, "0.8", "0.04"),
        _configuration(3, "0.8", "0.05"),
        _configuration(4, "1.0", "0.04"),
        _configuration(5, "1.0", "0.05"),
    ]
    fake_service.answers[("GET", f"/runs/{RUN_A}/results")] = [
        (200, _results(configs))
    ]
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    _wait_complete(page)
    assert _column(page, 0)[2] == "0.2%"
    page.locator("#curve-details summary").click()
    assert "0.2%" in page.locator("#curve-data-wrap").inner_text()


def test_curve_and_its_parameters(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    _wait_complete(page)

    def lines() -> list[tuple[str, list[tuple[float, float]]]]:
        expect(page.locator("#curve-details")).to_be_visible()
        return [
            (item["label"], [(point["x"], round(point["y"], 6)) for point in item["data"]])
            for item in _datasets(page, "curve-chart")
        ]

    assert lines() == [
        ("equity_allocation: 0.6", [(0.04, 80), (0.05, 75)]),
        ("equity_allocation: 0.8", [(0.04, 70), (0.05, 65)]),
        ("equity_allocation: 1.0", [(0.04, 60), (0.05, 55)]),
    ]
    page.locator("#curve-details summary").click()
    assert page.locator("#curve-data-wrap tr").all_inner_texts() == [
        "WITHDRAWAL_RATE\t0.6\t0.8\t1.0",
        "0.04\t80.0%\t70.0%\t60.0%",
        "0.05\t75.0%\t65.0%\t55.0%",
    ]

    # The new parameter was the one of the lines: the page shows the one that is chosen.
    base = f"/api/v1/compare/curve?run={RUN_A}&index=0"
    with page.expect_response(f"**{base}&x=equity_allocation"):
        page.locator("#curve-x-select").select_option("equity_allocation")
    expect(page.locator("#curve-line-select")).to_have_value("withdrawal_rate")
    assert lines() == [
        ("withdrawal_rate: 0.04", [(0.6, 80), (0.8, 70), (1.0, 60)]),
        ("withdrawal_rate: 0.05", [(0.6, 75), (0.8, 65), (1.0, 55)]),
    ]
    with page.expect_response(f"**{base}&x=equity_allocation&line="):
        page.locator("#curve-line-select").select_option("")
    expect(page.locator("#curve-fixed")).to_have_text("Fixed: withdrawal_rate: 0.04")
    assert lines() == [("Success rate", [(0.6, 80), (0.8, 70), (1.0, 60)])]


def test_start_months_of_a_pair(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1), (RUN_A, 2)))
    _wait_complete(page)
    buttons = page.locator("#start-months-table-wrap button")
    assert buttons.all_inner_texts() == ["1 of 3", "1 of 3"]
    first = page.get_by_role(
        "button", name="1 start months fail in B but not in A, of 3."
    )
    second = page.get_by_role(
        "button", name="1 start months fail in B but not in C, of 3."
    )
    expect(first).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#start-months-detail")).to_have_text("1966: Feb")
    second.press("Enter")
    expect(second).to_have_attribute("aria-pressed", "true")
    expect(first).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#trajectory-month-select")).to_have_value("1966-02")

    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 2)))
    _wait_complete(page)
    expect(page.locator("#start-months-empty")).to_have_text(
        "The same start months fail in all of them."
    )


def test_trajectories_of_one_month_in_two_runs(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    def cohorts() -> list[tuple[str, str]]:
        return [
            (request.path.split("/")[2], request.query["first_cohort"])
            for request in fake_service.requests
            if request.path.endswith("/trajectories")
        ]

    page.goto(_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    _wait_complete(page)
    assert [item["label"] for item in _datasets(page, "trajectory-chart")] == ["A Run A", "B Run B"]
    assert cohorts() == [(RUN_A, "1"), (RUN_B, "0")]

    page.route(
        f"**/api/v1/runs/{RUN_A}/configurations/0/trajectories/2",
        lambda route: route.fulfill(
            status=409, json={"detail": {"error": {"code": "x", "message": "The data changed."}}}
        ),
    )
    page.locator("#trajectory-month-select").select_option("1966-03")
    expect(page.locator("#trajectory-error")).to_have_text("A: The data changed.")
    assert [item["label"] for item in _datasets(page, "trajectory-chart")] == ["B Run B"]
    assert cohorts()[2:] == [(RUN_B, "1")]


def test_warnings_of_two_runs(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", f"/runs/{RUN_B}")] = [
        (200, _run(RUN_B, "Run B", data_hash="f" * 64))
    ]
    page.goto(_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    _wait_complete(page)
    expect(page.locator("#compare-warnings")).to_have_text(
        "The runs use different data.\n"
        "The configurations do not have the same start months; only common ones are compared."
    )
    expect(page.locator("#figures-table-wrap")).to_contain_text("The parameters are the same.")


def test_different_currencies_are_refused_and_can_be_removed(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    dollars = _configuration(0, "0.6", "0.04") | {"currency": "USD"}
    fake_service.answers[("GET", f"/runs/{RUN_B}/results")] = [(200, _results([dollars]))]
    page.goto(_url(app_server, (RUN_A, 0), (RUN_B, 0)))
    expect(page.locator("#figures-error")).to_have_text(
        "The runs use different currencies: EUR and USD."
    )
    expect(page.locator("#curve-card")).to_be_hidden()
    expect(page.locator("#compare-config-select")).to_be_enabled()
    page.locator(".compare-remove").nth(1).click()
    expect(page.locator(".compare-config-meta")).to_contain_text("Run A")
    expect(page.locator("#figures-card")).to_be_hidden()


def test_picker_without_runs_and_with_an_error(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", "/runs")] = [(200, {"runs": [], "next": None})]
    page.goto(f"{app_server.url}/compare")
    expect(page.locator("#compare-no-runs a")).to_have_attribute("href", "/study/edit")
    expect(page.locator("#compare-run-select")).to_be_hidden()

    fake_service.answers[("GET", "/runs")] = []
    fake_service.refuse("GET", "/runs", 503, "The database does not answer.")
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    expect(page.locator("#compare-picker-error")).to_have_text("The database does not answer.")
    expect(page.locator("#trajectory-card")).to_be_visible()
    expect(page.locator("#trajectory-loading")).to_be_hidden()
    assert _column(page, 0)[0] == "0.04"


def test_preselected_run_and_more_pages(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", "/runs")] = [
        (200, {"runs": [_run(RUN_A, "Run A")], "next": RUN_A}),
        (200, {"runs": [_run(RUN_B, "Run B")], "next": None}),
    ]
    page.goto(f"{app_server.url}/compare?run={RUN_B}")  # not in the first page
    expect(page.locator("#compare-add")).to_be_enabled()
    expect(page.locator("#compare-run-select")).to_have_value(RUN_B)
    page.locator("#compare-config-select").select_option("1")
    page.locator("#compare-load-more").press("Enter")
    expect(page.locator("#compare-load-more")).to_be_hidden()
    expect(page.locator("#compare-run-select")).to_be_focused()
    expect(page.locator("#compare-run-select")).to_have_value(RUN_B)
    expect(page.locator("#compare-config-select")).to_have_value("1")
    expect(page.locator("#compare-add")).to_be_enabled()


def test_preselected_run_that_is_not_completed(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", "/runs")] = [
        (200, {"runs": [_run(RUN_A, "Run A")], "next": None})
    ]
    fake_service.answers[("GET", f"/runs/{RUN_B}")] = [
        (200, _run(RUN_B, "Run B", state="running"))
    ]
    page.goto(f"{app_server.url}/compare?run={RUN_B}")
    expect(page.locator("#compare-add")).to_be_enabled()
    expect(page.locator("#compare-picker-error")).to_have_text(
        "The preselected run is not completed."
    )
    expect(page.locator("#compare-run-select")).to_have_value(RUN_A)


def test_a_late_answer_does_not_replace_the_newer_comparison(
    page: Page, app_server: SimpleNamespace
) -> None:
    # Without an abort, only the generation number protects the page.
    page.add_init_script("AbortController.prototype.abort = () => {}")
    held: list[Route] = []
    page.route("**/api/v1/compare?*1%3A2", lambda route: held.append(route))
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1), (RUN_A, 2)))
    expect(page.locator("#compare-config-select")).to_be_enabled()
    expect(page.locator(".compare-remove")).to_have_count(3)
    page.locator(".compare-remove").nth(2).click()
    _wait_complete(page)
    assert len(held) == 1
    with page.expect_response("**/api/v1/compare?*1%3A2"):
        held[0].continue_()
    page.evaluate("() => new Promise(done => setTimeout(done, 100))")
    expect(page.locator(".compare-remove")).to_have_count(2)
    expect(page.locator("#figures-table-wrap thead th")).to_have_count(3)
    _wait_complete(page)


def test_a_late_run_does_not_fill_the_picker(page: Page, app_server: SimpleNamespace) -> None:
    held: list[Route] = []
    page.goto(f"{app_server.url}/compare?run={RUN_B}")
    expect(page.locator("#compare-add")).to_be_enabled()
    page.route(f"**/api/v1/runs/{RUN_A}/results", lambda route: held.append(route))
    page.locator("#compare-run-select").select_option(RUN_A)
    expect(page.locator("#compare-add")).to_be_disabled()
    page.locator("#compare-run-select").select_option(RUN_B)
    expect(page.locator("#compare-add")).to_be_enabled()
    assert len(held) == 1
    with page.expect_response(f"**/api/v1/runs/{RUN_A}/results"):
        held[0].continue_()
    page.evaluate("() => new Promise(done => setTimeout(done, 100))")
    expect(page.locator("#compare-config-select option")).to_have_count(2)


def test_without_chart_js_the_tables_are_there(page: Page, app_server: SimpleNamespace) -> None:
    page.route("**/static/vendor/**", lambda route: route.abort())
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    _wait_complete(page)
    expect(page.locator("#compare-chart-notice")).to_be_visible()
    assert _column(page, 0)[2] == "80.0%"
    expect(page.locator("#curve-data-wrap tbody tr")).to_have_count(2)
    expect(page.locator("#start-months-detail")).to_have_text("1966: Feb")
    expect(page.locator("#curve-chart")).to_be_hidden()


def test_a_wrong_address_says_so(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{_url(app_server, (RUN_A, 0), (RUN_A, 1))}&c=bad")
    _wait_complete(page)
    expect(page.locator("#compare-address-notice")).to_have_text(
        "The address has a configuration that is not valid."
    )


def test_six_configurations_fit_a_phone(page: Page, app_server: SimpleNamespace) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(_url(app_server, *((RUN_A, index) for index in range(6))))
    _wait_complete(page)
    expect(page.locator(".compare-remove")).to_have_count(6)
    assert page.evaluate(
        "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def test_links_from_the_runs_and_from_the_results(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answers[("GET", "/runs")] = [
        (200, {"runs": [_run(RUN_A, "Run A"), _run(RUN_B, "Run B", state="failed")], "next": None})
    ]
    page.goto(f"{app_server.url}/runs")
    link = page.locator('#runs-body a[data-action="compare"]')
    expect(link).to_have_count(1)
    expect(link).to_have_attribute("href", f"/compare?run={RUN_A}")

    page.goto(f"{app_server.url}/results/{RUN_A}")
    link = page.locator("#compare-configuration-link")
    expect(link).to_have_attribute("href", f"/compare?c={RUN_A}%3A0")
    page.locator("#p11-param-select").select_option("2")
    expect(link).to_have_attribute("href", f"/compare?c={RUN_A}%3A2")
    expect(page.locator("#p11-summary")).to_be_visible()


def test_a_start_month_that_a_third_configuration_lacks(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    # The only month that differs between the first two is not in the third.
    key = ("GET", f"/runs/{RUN_A}/outcomes", (("configuration_index", "5"), ("limit", "10000")))
    late = {"complete": True, "outcomes": _outcomes(5)[2:], "next": None}
    fake_service.query_answers[key] = [(200, late)]
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1), (RUN_A, 5)))
    _wait_complete(page)
    expect(page.locator("#start-months-detail")).to_have_text("1966: Feb")
    expect(page.locator("#trajectory-month-select")).to_have_value("1966-03")
    assert len(_datasets(page, "trajectory-chart")) == 3


def test_pairs_without_a_month_common_to_all(page: Page, app_server: SimpleNamespace) -> None:
    pairs = [
        {"failing": 0, "surviving": 1, "common": 5, "start_months": ["1966-02"]},
        {"failing": 1, "surviving": 0, "common": 5, "start_months": []},
    ]
    page.route(
        "**/api/v1/compare/start-months?*",
        lambda route: route.fulfill(json={"start_months": [], "pairs": pairs, "warnings": []}),
    )
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    expect(page.locator("#start-months-table-wrap button")).to_have_text("1 of 5")
    expect(page.locator("#trajectory-card")).to_be_hidden()
    expect(page.locator("#curve-details")).to_be_visible()
    expect(page.locator("#compare-add")).to_be_disabled()


@pytest.mark.parametrize("fails", [False, True])
def test_nothing_can_be_added_before_the_runs_arrive(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, fails: bool
) -> None:
    held: list[Route] = []
    page.route("**/api/v1/runs?*", lambda route: held.append(route))
    page.goto(f"{app_server.url}/compare")
    expect(page.locator("#compare-empty")).to_be_visible()
    expect(page.locator("#compare-add")).to_be_disabled()
    if fails:
        held[0].fulfill(status=503, json={"detail": "No answer."})
        expect(page.locator("#compare-picker-error")).to_have_text("No answer.")
        expect(page.locator("#compare-add")).to_be_disabled()
    else:
        held[0].continue_()
        expect(page.locator("#compare-add")).to_be_enabled()


def test_the_error_of_one_configuration_is_shown(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(_url(app_server, (RUN_A, 99)))
    expect(page.locator("#figures-error")).to_have_text("Configuration 99 not found.")
    expect(page.locator("#compare-add")).to_be_enabled()
    page.locator(".compare-remove").click()
    expect(page.locator("#figures-error")).to_be_hidden()


def test_a_repeated_configuration_of_the_address_counts_once(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 0), (RUN_A, 1)))
    _wait_complete(page)
    expect(page.locator(".compare-remove")).to_have_count(2)


def test_the_curve_is_based_on_the_chosen_configuration(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.goto(_url(app_server, (RUN_A, 0), (RUN_B, 1)))
    _wait_complete(page)
    with page.expect_response(f"**/api/v1/compare/curve?run={RUN_B}&index=1"):
        page.locator("#curve-base-select").select_option("1")
    expect(page.locator("#curve-details")).to_be_visible()
    assert [item["label"] for item in _datasets(page, "curve-chart")] == [
        "equity_allocation: 0.6",
        "equity_allocation: 0.7",
    ]


def test_each_card_shows_that_it_loads_and_its_own_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    held: dict[str, Route] = {}

    def hold(name: str, pattern: str) -> None:
        page.route(pattern, lambda route: held.update({name: route}))

    hold("figures", "**/api/v1/compare?*")
    hold("curve", "**/api/v1/compare/curve?*")
    hold("start-months", "**/api/v1/compare/start-months?*")
    page.goto(_url(app_server, (RUN_A, 0), (RUN_A, 1)))
    expect(page.locator("#compare-chosen-loading")).to_be_visible()
    expect(page.locator("#compare-config-select")).to_be_enabled()
    held["figures"].continue_()
    expect(page.locator("#figures-card")).to_be_visible()
    expect(page.locator("#compare-chosen-loading")).to_be_hidden()
    for name in ("curve", "start-months"):
        expect(page.locator(f"#{name}-loading")).to_be_visible()
        held[name].fulfill(status=503, json={"detail": f"No {name}."})
        expect(page.locator(f"#{name}-error")).to_have_text(f"No {name}.")
        expect(page.locator(f"#{name}-loading")).to_be_hidden()
    expect(page.locator("#figures-table-wrap")).to_be_visible()


@pytest.mark.parametrize("card", ["curve", "start-months", "trajectory"])
def test_a_late_answer_of_a_card_is_not_drawn(
    page: Page, app_server: SimpleNamespace, card: str
) -> None:
    # Without an abort, only the generation numbers protect the page.
    page.add_init_script("AbortController.prototype.abort = () => {}")
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    late = {
        "curve": "**/api/v1/compare/curve?*x=equity_allocation*",
        "start-months": "**/api/v1/compare/start-months?*1%3A5",
        "trajectory": f"**/api/v1/runs/{RUN_A}/configurations/0/trajectories/0",
    }[card]
    held: list[Route] = []
    page.route(late, lambda route: held.append(route))
    selection = [(RUN_A, 0), (RUN_A, 1)] + ([(RUN_A, 5)] if card == "start-months" else [])
    page.goto(_url(app_server, *selection))
    if card == "curve":
        _wait_complete(page)
        page.locator("#curve-x-select").select_option("equity_allocation")
        expect(page.locator("#curve-loading")).to_be_visible()
        page.locator("#curve-base-select").select_option("1")
    elif card == "start-months":
        expect(page.locator("#start-months-loading")).to_be_visible()
        expect(page.locator("#compare-config-select")).to_be_enabled()
        page.locator(".compare-remove").nth(2).click()
    else:
        _wait_complete(page)
        page.locator("#trajectory-month-select").select_option("1966-01")
        expect(page.locator("#trajectory-loading")).to_be_visible()
        page.locator("#trajectory-month-select").select_option("1966-03")
    _wait_complete(page)
    assert len(held) == 1
    chart = "() => ['curve-chart', 'trajectory-chart'].map(id => Chart.getChart(id).id)"
    table = page.locator("#start-months-table-wrap").inner_text()
    before = page.evaluate(chart)
    with page.expect_response(late):
        held[0].continue_()
    page.evaluate("() => new Promise(done => setTimeout(done, 150))")
    assert page.evaluate(chart) == before
    assert page.locator("#start-months-table-wrap").inner_text() == table
    _wait_complete(page)
    assert errors == []  # Chart.js refuses to draw twice on a canvas


@pytest.mark.parametrize("chosen", [RUN_A, RUN_B])
def test_more_pages_after_the_last_run_read_was_deleted(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, chosen: str
) -> None:
    new = "33333333-3333-4333-8333-333333333333"
    first = [_run(RUN_A, "Run A")]
    fake_service.answers[("GET", "/runs")] = [
        (200, {"runs": [*first, _run(RUN_B, "Run B")], "next": RUN_B}),
        (404, {"error": {"code": "run_not_found", "message": "there is no run"}}),
        (503, {"error": {"code": "x", "message": "The database does not answer."}}),
        (200, {"runs": first, "next": RUN_A}),
        (200, {"runs": [_run(new, "Run C")], "next": None}),
    ]
    page.goto(f"{app_server.url}/compare")
    run, configuration = page.locator("#compare-run-select"), page.locator("#compare-config-select")
    run.select_option(chosen)
    expect(configuration).to_be_enabled()
    configuration.select_option("1")

    more = page.locator("#compare-load-more")
    more.click()
    expect(page.locator("#compare-picker-error")).to_have_text("The database does not answer.")
    # A choice that still exists is kept, and the other one is replaced by a whole one.
    expect(run).to_have_value(RUN_A)
    expect(configuration).to_have_value("1" if chosen == RUN_A else "0")
    expect(page.locator("#compare-add")).to_be_enabled()

    more.click()
    expect(page.locator("#compare-picker-error")).to_be_hidden()
    more.click()
    expect(more).to_be_hidden()
    assert run.locator("option").evaluate_all("items => items.map(item => item.value)") == [
        RUN_A,
        new,
    ]
    expect(configuration).to_have_value("1" if chosen == RUN_A else "0")
