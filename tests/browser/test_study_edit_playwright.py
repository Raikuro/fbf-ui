"""Browser tests for preserving study configuration in the form."""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import urllib.request
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright

from fbf.ui.main import create_app

APP_HOST = "127.0.0.1"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((APP_HOST, 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def app_server() -> Generator[SimpleNamespace]:
    port = _free_port()
    url = f"http://{APP_HOST}:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(),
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
def browser(app_server: SimpleNamespace) -> Generator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(headless=True)
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Generator[Page]:
    context: BrowserContext = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    yield page
    context.close()


def _valid_response() -> dict[str, Any]:
    return {"is_valid": True, "unit_count": 1, "errors": []}


def _preview_response() -> dict[str, Any]:
    return {
        "study_name": "Loaded Study",
        "description": "Loaded",
        "version": "1.0",
        "data_dir": "datasets",
        "dataset_identifier": None,
        "allocation_policy_type": "ConstantAllocationPolicy",
        "allocation_values": [0.0, 1.0],
        "withdrawal_policy_type": "Part49WithdrawalPolicy",
        "withdrawal_values": [0.04],
        "horizon_years": [30],
        "final_value_target_values": None,
        "num_cohorts": 1,
        "num_parameter_configs": 1,
        "total_simulation_units": 1,
        "cohort_date_start": "1970-01-01",
        "cohort_date_end": "1970-01-01",
        "parameter_axes": [],
        "experiment_horizon_months": 361,
        "initial_wealth": "1000000.00",
    }


def _fulfill(route: Any, payload: dict[str, Any], status: int = 200) -> None:
    route.fulfill(
        status=status,
        content_type="application/json",
        body=json.dumps(payload),
    )


def _load_yaml(page: Page, yaml_content: str) -> None:
    dto = {
        "name": "Loaded Study",
        "description": "Loaded",
        "version": "1.0",
        "data_dir": None,
        "dataset_identifier": None,
        "allocation_policy_type": "ConstantAllocationPolicy",
        "allocation_policy_values": [0.0, 1.0],
        "withdrawal_policy_type": "Part49WithdrawalPolicy",
        "withdrawal_policy_values": [0.04],
        "horizon_years": [30],
        "final_value_target_values": None,
        "source_yaml": yaml_content,
    }
    page.route(
        "**/api/v1/study/parse-text",
        lambda route: _fulfill(route, dto),
    )
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Load from File").click()
    chooser.value.set_files(
        {
            "name": "study.yaml",
            "mimeType": "application/yaml",
            "buffer": yaml_content.encode("utf-8"),
        }
    )
    expect(page.locator("#source-notice")).to_be_visible()
    expect(page.locator("#withdrawal-type")).to_have_value("Part49WithdrawalPolicy")


def _open(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{app_server.url}/study/edit")


def test_new_form_sends_defaults_and_no_target(page: Page, app_server: SimpleNamespace) -> None:
    captured: list[dict[str, Any]] = []

    def validate(route: Any) -> None:
        captured.append(route.request.post_data_json)
        _fulfill(route, _valid_response())

    page.route("**/api/v1/study/validate-form", validate)
    _open(page, app_server)
    page.locator("#study-name").fill("New Study")
    page.locator("#study-data-dir").fill("datasets")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()

    assert captured[-1]["allocation_policy_values"] == [0.6]
    assert captured[-1]["withdrawal_policy_values"] == [0.04]
    assert captured[-1]["horizon_years"] == [30]
    assert captured[-1]["final_value_target_values"] is None


def test_loaded_study_source_and_zero_values_reach_preview_and_execute(
    page: Page, app_server: SimpleNamespace
) -> None:
    yaml_content = (
        "metadata:\n  name: Loaded Study\n"
        "allocation_policy:\n  type: ConstantAllocationPolicy\n"
        "  equity_allocation: [0.0, 1.0]\n"
        "withdrawal_policy:\n  type: Part49WithdrawalPolicy\n"
        "  withdrawal_rate: [0.04]\n"
        "cohorts:\n  horizon_years: [30]\n"
        "expense_ratio: 0.01\ndebt: true\n"
    )
    preview_requests: list[dict[str, Any]] = []
    execute_requests: list[dict[str, Any]] = []
    _open(page, app_server)
    page.locator("#study-data-dir").fill("datasets")
    _load_yaml(page, yaml_content)

    def preview(route: Any) -> None:
        preview_requests.append(route.request.post_data_json)
        _fulfill(route, _preview_response())

    def execute(route: Any) -> None:
        execute_requests.append(route.request.post_data_json)
        _fulfill(
            route,
            {
                "job_id": "browser-test-job",
                "status": "COMPLETED",
                "total_units": 0,
                "progress_percentage": 0,
                "units_completed": 0,
                "error_message": None,
            },
            status=201,
        )

    page.route("**/api/v1/study/preview", preview)
    page.route("**/api/v1/run/execute-config", execute)
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/run/execute-config"):
        page.get_by_role("button", name="Execute Study").click()

    for request in (preview_requests[-1], execute_requests[-1]):
        assert request["source_yaml"] == yaml_content
        assert request["allocation_policy_values"] == [0.0, 1.0]
        assert request["withdrawal_policy_type"] == "Part49WithdrawalPolicy"
        assert request["data_dir"] == "datasets"


def test_blank_array_value_blocks_requests_and_shows_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    requests: list[dict[str, Any]] = []

    def validate(route: Any) -> None:
        requests.append(route.request.post_data_json)
        _fulfill(route, _valid_response())

    page.route(
        "**/api/v1/study/validate-form",
        validate,
    )
    _open(page, app_server)
    page.locator("#study-name").fill("Invalid Study")
    page.locator("#study-data-dir").fill("datasets")
    page.locator("#allocation-values-array input").first.fill("")
    page.get_by_role("button", name="Validate Configuration").click()

    expect(page.locator("#allocation-values-error")).to_contain_text("finite number")
    expect(page.locator("#validation-status")).to_contain_text("Invalid Configuration")
    expect(page.locator("#preview-btn")).to_be_disabled()
    expect(page.locator("#execute-btn")).to_be_disabled()
    assert requests == []


def test_reset_clears_source_yaml_and_dynamic_policy_option(
    page: Page, app_server: SimpleNamespace
) -> None:
    yaml_content = "metadata:\n  name: Loaded Study\n"
    captured: list[dict[str, Any]] = []
    _open(page, app_server)
    _load_yaml(page, yaml_content)
    page.get_by_role("button", name="Reset Form").click()
    expect(page.locator("#source-notice")).to_be_hidden()
    expect(page.locator("#withdrawal-type option")).to_have_count(3)

    def validate(route: Any) -> None:
        captured.append(route.request.post_data_json)
        _fulfill(route, _valid_response())

    page.route("**/api/v1/study/validate-form", validate)
    page.locator("#study-name").fill("Reset Study")
    page.locator("#study-data-dir").fill("datasets")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    assert captured[-1]["source_yaml"] is None


def test_editing_after_preview_disables_execute(page: Page, app_server: SimpleNamespace) -> None:
    _open(page, app_server)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    page.route(
        "**/api/v1/study/preview",
        lambda route: _fulfill(route, _preview_response()),
    )
    page.locator("#study-name").fill("Preview Study")
    page.locator("#study-data-dir").fill("datasets")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    # Disabled at once, without waiting for the delayed validation.
    disabled = page.evaluate(
        """() => {
            document.getElementById('study-name').dispatchEvent(
                new Event('input', { bubbles: true }));
            return document.getElementById('execute-btn').disabled;
        }"""
    )
    assert disabled


def test_loading_a_study_invalidates_the_previous_preview(
    page: Page, app_server: SimpleNamespace
) -> None:
    _open(page, app_server)
    page.route(
        "**/api/v1/study/preview", lambda route: _fulfill(route, _preview_response())
    )
    _load_yaml(page, "first")
    page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()

    _load_yaml(page, "second")

    expect(page.locator("#execute-btn")).to_be_disabled()
    expect(page.locator("#study-plan-preview")).to_be_hidden()


def test_a_run_started_before_an_edit_is_still_shown(
    page: Page, app_server: SimpleNamespace
) -> None:
    held: list[Any] = []
    job = {
        "job_id": "slow-start",
        "status": "COMPLETED",
        "total_units": 1,
        "progress_percentage": 100,
        "units_completed": 1,
        "error_message": None,
    }
    _open(page, app_server)
    page.route(
        "**/api/v1/study/preview", lambda route: _fulfill(route, _preview_response())
    )
    page.route("**/api/v1/run/execute-config", lambda route: held.append(route))
    page.route("**/api/v1/run/status/*", lambda route: _fulfill(route, job))
    _load_yaml(page, "study")
    page.get_by_role("button", name="Preview Study Plan").click()
    with page.expect_request("**/api/v1/run/execute-config"):
        page.get_by_role("button", name="Execute Study").click()
    page.locator("#study-name").fill("Edited while starting")
    with page.expect_response("**/api/v1/run/status/*"):
        _fulfill(held[0], job, status=201)

    expect(page.locator("#exec-job-id")).to_have_text("slow-start")
    expect(page.locator("#preview-btn")).to_be_enabled()
    expect(page.locator("#execute-btn")).to_be_disabled()


def test_fractional_horizon_is_reported(page: Page, app_server: SimpleNamespace) -> None:
    _open(page, app_server)
    page.locator("#horizon-years-array input").first.fill("30.5")

    expect(page.locator("#validation-errors")).to_contain_text("horizon_years")
    expect(page.locator("#preview-btn")).to_be_disabled()


def test_export_shows_the_yaml_of_the_loaded_study(
    page: Page, app_server: SimpleNamespace
) -> None:
    exported: list[dict[str, Any]] = []

    def export(route: Any) -> None:
        exported.append(route.request.post_data_json)
        _fulfill(route, {"yaml_content": "expense_ratio: 0.01"})

    _open(page, app_server)
    page.route("**/api/v1/study/export", export)
    _load_yaml(page, "expense_ratio: 0.01")
    page.get_by_role("button", name="Export as YAML").click()

    expect(page.locator("#yaml-content")).to_have_text("expense_ratio: 0.01")
    assert exported[0]["source_yaml"] == "expense_ratio: 0.01"


@pytest.mark.parametrize("name", ["", "Two\nLines", "Block name\n"])
def test_loading_and_touching_nothing_keeps_the_exact_name(
    page: Page, app_server: SimpleNamespace, name: str
) -> None:
    study = (
        f"metadata: {{name: {json.dumps(name)}}}\n"
        "allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}\n"
        "withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}\n"
        "cohorts: {horizon_years: [30]}\n"
    )
    _open(page, app_server)
    with (
        page.expect_request("**/api/v1/study/validate-form") as request,
        page.expect_file_chooser() as chooser,
    ):
        page.get_by_role("button", name="Load from File").click()
        chooser.value.set_files(
            {"name": "s.yaml", "mimeType": "text/yaml", "buffer": study.encode()}
        )
    assert request.value.post_data_json["name"] == name


def test_failed_validation_request_is_shown(page: Page, app_server: SimpleNamespace) -> None:
    page.route("**/api/v1/study/validate-form", lambda route: route.abort())
    _open(page, app_server)
    page.locator("#study-name").fill("Study")

    expect(page.locator("#validation-errors")).to_be_visible()
    expect(page.locator("#validation-status")).to_contain_text("Invalid")


def test_reset_discards_a_file_that_is_still_loading(
    page: Page, app_server: SimpleNamespace
) -> None:
    held: list[Any] = []
    _open(page, app_server)
    page.route("**/api/v1/study/parse-text", lambda route: held.append(route))
    with (
        page.expect_request("**/api/v1/study/parse-text"),
        page.expect_file_chooser() as chooser,
    ):
        page.get_by_role("button", name="Load from File").click()
        chooser.value.set_files(
            {"name": "s.yaml", "mimeType": "text/yaml", "buffer": b"late"}
        )
    page.get_by_role("button", name="Reset Form").click()
    with page.expect_response("**/api/v1/study/parse-text"):
        _fulfill(held[0], {"name": "Late", "source_yaml": "late"})
    page.wait_for_timeout(100)

    expect(page.locator("#study-name")).to_have_value("")
    expect(page.locator("#source-notice")).to_be_hidden()
