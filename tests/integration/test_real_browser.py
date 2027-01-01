"""Small end-to-end browser flows with Chromium, the UI, a real service, and PostgreSQL."""

from __future__ import annotations

import contextlib
import socket
import threading
import zipfile
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations
from types import SimpleNamespace
from typing import Any, cast

import httpx2
import pytest
import uvicorn
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    expect,
    sync_playwright,
)
from real_service import (
    _DEADLINE_SECONDS,
    _STUDY,
    RealService,
    _completed,
    _create_run,
    _get,
    _post,
    real_service,
)

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

_APP_HOST = "127.0.0.1"
_TIMEOUT_MS = _DEADLINE_SECONDS * 1000
_REFUSED_STUDY = _STUDY.replace(
    "start_date: 1960-01-01", "start_date: 1800-01-01"
).replace("end_date: 1970-12-01", "end_date: 1801-12-01")
_UNSUPPORTED_STUDY = _STUDY.replace("FixedRealWithdrawalPolicy", "Part49WithdrawalPolicy")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((_APP_HOST, 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def service(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RealService]:
    with real_service(tmp_path_factory.mktemp("service")) as service:
        yield service


@pytest.fixture(scope="module")
def app_server(service: RealService) -> Iterator[SimpleNamespace]:
    port = _free_port()
    url = f"http://{_APP_HOST}:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(Settings(api_url=service.url)),
            host=_APP_HOST,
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
    try:
        with httpx2.Client(base_url=url, timeout=_DEADLINE_SECONDS) as api:
            service.wait_until(
                lambda: server.started and api.get("/api/v1/runs").status_code == 200,
                "the UI did not reach the service",
            )
            yield SimpleNamespace(url=url, api=api)
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser_context() -> Iterator[BrowserContext]:
    with sync_playwright() as playwright:
        browser: Browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        yield context
        context.close()
        browser.close()


@pytest.fixture
def page(browser_context: BrowserContext) -> Iterator[Page]:
    page = browser_context.new_page()
    yield page
    page.close()


@pytest.fixture(scope="module")
def completed_run(app_server: SimpleNamespace) -> str:
    api: httpx2.Client = app_server.api
    uuid = _create_run(api, _STUDY)
    _completed(api, uuid)
    return uuid


def _load_study(page: Page, app_server: SimpleNamespace, text: str) -> None:
    page.goto(f"{app_server.url}/study/edit")
    page.locator("details.swr-details summary").click()
    page.locator("#study-yaml").fill(text)
    page.get_by_role("button", name="Load Text").click()
    expect(page.locator("#preview-btn")).to_be_enabled(timeout=_TIMEOUT_MS)


def _start_execution(page: Page) -> str:
    page.locator("#execute-btn").click()
    expect(page.locator("#exec-job-id")).not_to_have_text("-", timeout=_TIMEOUT_MS)
    return page.locator("#exec-job-id").inner_text().strip()


def _definitions(page: Page, selector: str) -> dict[str, str]:
    return cast(
        dict[str, str],
        page.locator(selector).evaluate(
            """(dl) => {
                const values = {};
                for (let i = 0; i + 1 < dl.children.length; i += 2) {
                    values[dl.children[i].textContent] = dl.children[i + 1].textContent;
                }
                return values;
            }"""
        ),
    )


def _expected_money(value: str, currency: str) -> str:
    return f"{Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP):,} {currency}"


def _from_service(service: RealService, path: str) -> Any:
    """Ask the service directly: the UI could give its page and its API the same wrong figure."""
    response = httpx2.get(service.url + path, timeout=_DEADLINE_SECONDS)
    assert response.status_code == 200, response.text
    return response.json()


def _expected_rate(config: dict[str, Any]) -> str:
    percent = Decimal(config["successes"]) * 100 / config["simulations"]
    return f"{percent.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def _expected_summary(config: dict[str, Any]) -> dict[str, str]:
    simulations, successes = config["simulations"], config["successes"]
    currency = config["currency"]
    return {
        "Simulations": str(simulations),
        "Successful": str(successes),
        "Failed": str(simulations - successes),
        "Success Rate": _expected_rate(config),
        "Lowest Final Wealth": _expected_money(config["lowest_final_wealth"], currency),
        "Median Final Wealth": _expected_money(config["median_final_wealth"], currency),
        "Highest Final Wealth": _expected_money(config["highest_final_wealth"], currency),
    }


def test_load_preview_run_and_results(
    page: Page, app_server: SimpleNamespace, service: RealService
) -> None:
    _load_study(page, app_server, _STUDY)
    page.locator("#preview-btn").click()
    expect(page.locator("#study-plan-preview")).to_be_visible(timeout=_TIMEOUT_MS)
    expect(page.locator("#execute-btn")).to_be_enabled(timeout=_TIMEOUT_MS)
    preview_units = (
        page.locator("#preview-content tr")
        .filter(has_text="Total Simulation Units")
        .locator("strong")
        .inner_text()
        .strip()
    )
    uuid = _start_execution(page)
    expect(page.locator("#exec-status")).to_have_text(
        "completed", timeout=_TIMEOUT_MS
    )
    run = _from_service(service, f"/runs/{uuid}")
    assert preview_units == str(run["units"])
    expect(page.locator("#exec-results-link")).to_be_visible(timeout=_TIMEOUT_MS)
    page.locator("#exec-results-link").click()
    expect(page).to_have_url(
        f"{app_server.url}/results/{uuid}", timeout=_TIMEOUT_MS
    )
    expect(page.locator("#summary-grid")).to_be_visible(timeout=_TIMEOUT_MS)
    configurations = _from_service(service, f"/runs/{uuid}/results")["configurations"]
    assert configurations
    expect(page.locator("#p11-param-select option")).to_have_count(
        len(configurations), timeout=_TIMEOUT_MS
    )
    for config in configurations:
        index = config["configuration_index"]
        page.locator("#p11-param-select").select_option(str(index))
        expect(page.locator("#p11-param-select")).to_have_value(str(index))
        actual = _definitions(page, "#summary-grid dl")
        expected = _expected_summary(config)
        for label, value in expected.items():
            assert actual[label] == value, (index, label, actual[label], value)


def test_compare_two_configurations(
    page: Page, app_server: SimpleNamespace, service: RealService, completed_run: str
) -> None:
    configurations = _from_service(service, f"/runs/{completed_run}/results")["configurations"]
    first_index, second_index = next(
        (first["configuration_index"], second["configuration_index"])
        for first, second in combinations(configurations, 2)
        if _expected_summary(first) != _expected_summary(second)
    )

    page.goto(f"{app_server.url}/results/{completed_run}?configuration={first_index}")
    expect(page.locator("#summary-grid")).to_be_visible(timeout=_TIMEOUT_MS)
    expect(page.locator("#p11-param-select")).to_have_value(str(first_index))
    summaries = [_definitions(page, "#summary-grid dl")]
    page.locator("#p11-param-select").select_option(str(second_index))
    expect(page.locator("#p11-param-select")).to_have_value(str(second_index))
    summaries.append(_definitions(page, "#summary-grid dl"))

    page.goto(
        f"{app_server.url}/compare?c={completed_run}:{first_index}"
        f"&c={completed_run}:{second_index}"
    )
    expect(page.locator("#figures-table-wrap table")).to_be_visible(
        timeout=_TIMEOUT_MS
    )
    rows = cast(
        dict[str, list[str]],
        page.locator("#figures-table-wrap table").evaluate(
            """(table) => {
                const rows = {};
                for (const tr of table.querySelectorAll('tbody tr')) {
                    const cells = Array.from(tr.children).map(cell => cell.textContent);
                    rows[cells[0]] = cells.slice(1);
                }
                return rows;
            }"""
        ),
    )
    labels = {
        "Simulations": "Simulations",
        "Success rate": "Success Rate",
        "Lowest final wealth": "Lowest Final Wealth",
        "Median final wealth": "Median Final Wealth",
        "Highest final wealth": "Highest Final Wealth",
    }
    columns: list[list[str]] = [[], []]
    for compare_label, results_label in labels.items():
        for position in range(2):
            value = rows[compare_label][position]
            columns[position].append(value)
            expected = summaries[position][results_label]
            assert value == expected, (compare_label, position, value, expected)
    assert columns[0] != columns[1]


def test_export_and_load_again(
    page: Page, app_server: SimpleNamespace, service: RealService, completed_run: str
) -> None:
    page.goto(f"{app_server.url}/runs/{completed_run}")
    button = page.locator("#export-package-btn")
    expect(button).to_be_visible(timeout=_TIMEOUT_MS)
    with page.expect_download(timeout=_TIMEOUT_MS) as pending:
        button.click()
    path = pending.value.path()
    assert path is not None
    with zipfile.ZipFile(path) as archive:
        study_text = archive.read("study.yaml").decode()

    _load_study(page, app_server, study_text)
    page.locator("#preview-btn").click()
    expect(page.locator("#execute-btn")).to_be_enabled(timeout=_TIMEOUT_MS)
    new_uuid = _start_execution(page)
    assert new_uuid != completed_run
    expect(page.locator("#exec-status")).to_have_text(
        "completed", timeout=_TIMEOUT_MS
    )
    original = _from_service(service, f"/runs/{completed_run}")
    new = _from_service(service, f"/runs/{new_uuid}")
    assert new["definition_hash"] == original["definition_hash"]


@pytest.mark.parametrize(
    ("study", "expected"),
    [
        (_REFUSED_STUDY, "no feasible cohorts"),
        (_UNSUPPORTED_STUDY, "does not support this study yet"),
    ],
)
def test_a_study_the_service_refuses(
    page: Page, app_server: SimpleNamespace, study: str, expected: str
) -> None:
    api: httpx2.Client = app_server.api
    before = [run["uuid"] for run in _get(api, "/runs")["runs"]]
    form = _post(api, "/study/parse-text", {"yaml_content": study})
    error = _post(api, "/runs", form, 422)
    message = error["detail"]["error"]["message"]
    assert expected in message.lower()
    page.goto(f"{app_server.url}/study/edit")
    page.locator("details.swr-details summary").click()
    page.locator("#study-yaml").fill(study)
    page.get_by_role("button", name="Load Text").click()
    expect(page.locator("#validation-errors")).to_be_visible(timeout=_TIMEOUT_MS)
    expect(page.locator("#validation-errors")).to_contain_text(
        message, timeout=_TIMEOUT_MS
    )
    expect(page.locator("#preview-btn")).to_be_disabled()
    expect(page.locator("#execute-btn")).to_be_disabled()
    after = [run["uuid"] for run in _get(api, "/runs")["runs"]]
    assert after == before


def test_a_study_that_fails_while_it_runs(
    page: Page, app_server: SimpleNamespace, service: RealService
) -> None:
    _load_study(page, app_server, _STUDY)
    page.locator("#preview-btn").click()
    expect(page.locator("#execute-btn")).to_be_enabled(timeout=_TIMEOUT_MS)
    service.stop_work()
    renamed = False
    try:
        uuid = _start_execution(page)
        data_file = service.data_dir / "spx_tr_real.csv"
        broken_file = service.data_dir / "spx_tr_real.csv.broken"
        data_file.rename(broken_file)
        renamed = True
        service.start_work()
        expect(page.locator("#exec-status")).to_have_text("failed", timeout=_TIMEOUT_MS)
        expect(page.locator("#exec-results-link")).to_be_hidden()
        expect(page.locator("#exec-run-link")).to_be_visible()
        page.locator("#exec-run-link").click()
        expect(page).to_have_url(f"{app_server.url}/runs/{uuid}", timeout=_TIMEOUT_MS)
        error_box = page.locator("#run-error")
        expect(error_box).to_be_visible(timeout=_TIMEOUT_MS)
        api: httpx2.Client = app_server.api
        run = _get(api, f"/runs/{uuid}")
        assert run["state"] == "failed"
        assert run["error"]
        assert _definitions(page, "#run-metadata")["State"] == "failed"
        assert error_box.text_content() == run["error"]
        expect(page.locator("#results-link")).to_be_hidden()
    finally:
        if renamed:
            broken_file.rename(data_file)
        service.start_work()


def test_cancel_a_queued_run(
    page: Page, app_server: SimpleNamespace, service: RealService
) -> None:
    api: httpx2.Client = app_server.api
    service.stop_work()
    try:
        uuid = _create_run(api, _STUDY)
        page.goto(f"{app_server.url}/runs/{uuid}")
        expect(page.locator("#run-metadata")).to_contain_text(
            "queued", timeout=_TIMEOUT_MS
        )
        expect(page.locator("#cancel-run-btn")).to_be_visible(timeout=_TIMEOUT_MS)
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#cancel-run-btn").click()
        expect(page.locator("#run-metadata")).to_contain_text(
            "cancelled", timeout=_TIMEOUT_MS
        )
        expect(page.locator("#results-link")).to_be_hidden()
        run = _from_service(service, f"/runs/{uuid}")
        assert (run["state"], run["batches_completed"]) == ("cancelled", 0)
        page.goto(f"{app_server.url}/results/{uuid}")
        expect(page.locator("#result-state")).to_be_visible(timeout=_TIMEOUT_MS)
        expect(page.locator("#result-state-value")).to_have_text("cancelled")
        expect(page.locator("#result-state")).to_contain_text("not completed")
        service.start_work()
        later_uuid = _create_run(api, _STUDY)
        _completed(api, later_uuid)
        still = _get(api, f"/runs/{uuid}")
        assert still["state"] == "cancelled"
    finally:
        service.start_work()


def test_the_service_stops_while_the_page_follows_a_run(
    page: Page, app_server: SimpleNamespace, service: RealService
) -> None:
    api: httpx2.Client = app_server.api
    service.stop_work()
    try:
        uuid = _create_run(api, _STUDY)
        page.goto(f"{app_server.url}/runs/{uuid}")
        expect(page.locator("#run-metadata")).to_contain_text(
            "queued", timeout=_TIMEOUT_MS
        )
        page.evaluate("window.__noReload = 'kept'")
        service.stop_serve()
        service.wait_until(
            lambda: api.get(f"/api/v1/runs/{uuid}").status_code == 503,
            "the UI did not report the stopped service",
        )
        response = api.get(f"/api/v1/runs/{uuid}")
        assert response.status_code == 503
        message = response.json()["detail"]["error"]["message"]
        error_box = page.locator("#run-page-error")
        expect(error_box).to_be_visible(timeout=_TIMEOUT_MS)
        expect(error_box).to_have_text(message, timeout=_TIMEOUT_MS)
        service.start_serve()
        service.wait_until(
            lambda: api.get(f"/api/v1/runs/{uuid}").status_code == 200,
            "the UI did not reach the restarted service",
        )
        service.start_work()
        expect(error_box).to_be_hidden(timeout=_TIMEOUT_MS)
        expect(page.locator("#run-metadata")).to_contain_text(
            "completed", timeout=_TIMEOUT_MS
        )
        expect(page.locator("#results-link")).to_be_visible(timeout=_TIMEOUT_MS)
        assert page.evaluate("window.__noReload") == "kept"
    finally:
        service.start_serve()
        service.start_work()


def test_a_stopped_service_keeps_what_was_typed(
    page: Page, app_server: SimpleNamespace, service: RealService
) -> None:
    page.goto(f"{app_server.url}/study/edit")
    page.locator("#study-name").fill("Typed by hand")
    page.locator("details.swr-details summary").click()
    page.locator("#study-yaml").fill(_STUDY)
    service.stop_serve()
    try:
        page.get_by_role("button", name="Load Text").click()
        expect(page.locator("#study-load-error")).to_contain_text("fbf-api does not answer")
        page.get_by_role("button", name="Validate Configuration").click()
        expect(page.locator("#validation-errors")).to_contain_text("fbf-api does not answer")
        expect(page.locator("#study-name")).to_have_value("Typed by hand")
        expect(page.locator("#study-yaml")).to_have_value(_STUDY)
    finally:
        service.start_serve()
        service.wait_until(
            lambda: app_server.api.get("/api/v1/runs").status_code == 200,
            "fbf-api did not come back",
        )
