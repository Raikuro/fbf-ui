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
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

APP_HOST = "127.0.0.1"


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
def _reset_fake(fake_service: FakeService) -> None:
    fake_service.answers.clear()
    fake_service.query_answers.clear()
    fake_service.requests.clear()
    fake_service.headers.clear()
    fake_service.read_studies()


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
        "allocation_policy_type": "ConstantAllocationPolicy",
        "allocation_values": [0.0, 1.0],
        "withdrawal_policy_type": "Part49WithdrawalPolicy",
        "withdrawal_values": [0.04],
        "horizon_years": [30],
        "final_value_target_values": None,
        "num_parameter_configs": 1,
        "total_simulation_units": 1,
        "parameter_axes": [],
        "initial_wealth": "1000000.00",
        "other_settings": None,
    }


def _run_response(**changes: Any) -> dict[str, Any]:
    return {
        "uuid": "11111111-1111-4111-8111-111111111111",
        "study_name": "Loaded Study",
        "state": "queued",
        "units": 1,
        "batches_total": 8,
        "batches_completed": 0,
        "progress_percentage": 0.0,
        "definition_hash": "d" * 64,
        "data_hash": "e" * 64,
        "core_version": "0.1.0.dev0",
        "created_at": "2026-12-29T10:00:00+00:00",
        "started_at": None,
        "finished_at": None,
        "error": None,
    } | changes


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


def _study_response(name: str, source_yaml: str = "study yaml") -> dict[str, Any]:
    return {
        "name": name,
        "description": "Loaded",
        "version": "1.0",
        "allocation_policy_type": "ConstantAllocationPolicy",
        "allocation_policy_values": [0.0, 1.0],
        "withdrawal_policy_type": "Part49WithdrawalPolicy",
        "withdrawal_policy_values": [0.04],
        "horizon_years": [30],
        "final_value_target_values": None,
        "source_yaml": source_yaml,
    }


def _open(page: Page, app_server: SimpleNamespace) -> None:
    page.goto(f"{app_server.url}/study/edit")


def test_load_from_path_submits_on_enter_and_populates_form(
    page: Page, app_server: SimpleNamespace
) -> None:
    posted: list[dict[str, Any]] = []

    def parse_path(route: Any) -> None:
        posted.append(route.request.post_data_json)
        _fulfill(route, _study_response("Path Study"))

    page.route("**/api/v1/study/parse-path", parse_path)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    _open(page, app_server)
    path = "examples/baseline_study.yaml"
    page.locator("#study-path").fill(path)
    with page.expect_response("**/api/v1/study/parse-path"):
        page.locator("#study-path").press("Enter")

    assert posted == [{"path": path}]
    expect(page.locator("#study-name")).to_have_value("Path Study")


def test_pasted_yaml_submits_exact_text_and_populates_form(
    page: Page, app_server: SimpleNamespace
) -> None:
    posted: list[dict[str, Any]] = []

    def parse_text(route: Any) -> None:
        posted.append(route.request.post_data_json)
        _fulfill(route, _study_response("Pasted Study", "metadata:\n  name: Pasted\n"))

    page.route("**/api/v1/study/parse-text", parse_text)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    _open(page, app_server)
    yaml_content = "metadata:\n  name: Pasted\nallocation_policy: {}\n"
    page.locator("details.swr-details").locator("summary").click()
    page.locator("#study-yaml").fill(yaml_content)
    with page.expect_response("**/api/v1/study/parse-text"):
        page.get_by_role("button", name="Load Text").click()

    assert posted == [{"yaml_content": yaml_content}]
    expect(page.locator("#study-name")).to_have_value("Pasted Study")


def test_refused_path_keeps_form_and_later_success_clears_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    attempts = 0

    def parse_path(route: Any) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            _fulfill(
                route,
                {
                    "detail": {
                        "error": {
                            "code": "FILE_NOT_FOUND",
                            "message": "Study file not found",
                        }
                    }
                },
                status=404,
            )
        else:
            _fulfill(route, _study_response("Loaded Later"))

    page.route("**/api/v1/study/parse-path", parse_path)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    _open(page, app_server)
    page.locator("#study-name").fill("Keep This Study")
    page.locator("#study-path").fill("missing.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()

    expect(page.locator("#study-load-error")).to_have_text("Study file not found")
    expect(page.locator("#study-name")).to_have_value("Keep This Study")
    page.locator("#study-path").fill("good.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()

    expect(page.locator("#study-name")).to_have_value("Loaded Later")
    expect(page.locator("#study-load-error")).to_be_hidden()


def test_load_error_message_is_rendered_as_text(
    page: Page, app_server: SimpleNamespace
) -> None:
    message = '<img src=x onerror="alert(1)"> not found'
    page.route(
        "**/api/v1/study/parse-path",
        lambda route: _fulfill(
            route,
            {"detail": {"error": {"code": "FILE_NOT_FOUND", "message": message}}},
            status=404,
        ),
    )
    _open(page, app_server)
    page.locator("#study-path").fill("missing.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()

    expect(page.locator("#study-load-error")).to_have_text(message)
    expect(page.locator("#study-load-error img")).to_have_count(0)


def test_late_success_from_old_load_does_not_replace_new_load(
    page: Page, app_server: SimpleNamespace
) -> None:
    held: list[Any] = []

    def parse_path(route: Any) -> None:
        if route.request.post_data_json["path"] == "slow.yaml":
            held.append(route)
        else:
            _fulfill(route, _study_response("Second Study"))

    page.route("**/api/v1/study/parse-path", parse_path)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    _open(page, app_server)
    page.locator("#study-path").fill("slow.yaml")
    with page.expect_request("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()
    page.locator("#study-path").fill("fast.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()
    expect(page.locator("#study-name")).to_have_value("Second Study")

    with page.expect_response("**/api/v1/study/parse-path"):
        _fulfill(held[0], _study_response("First Study"))
    page.wait_for_timeout(300)  # Time for the page to handle the late answer.
    expect(page.locator("#study-name")).to_have_value("Second Study")


def test_late_failure_from_old_load_does_not_show_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    held: list[Any] = []

    def parse_path(route: Any) -> None:
        if route.request.post_data_json["path"] == "slow.yaml":
            held.append(route)
        else:
            _fulfill(route, _study_response("Second Study"))

    page.route("**/api/v1/study/parse-path", parse_path)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    _open(page, app_server)
    page.locator("#study-path").fill("slow.yaml")
    with page.expect_request("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()
    page.locator("#study-path").fill("fast.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()
    expect(page.locator("#study-name")).to_have_value("Second Study")

    with page.expect_response("**/api/v1/study/parse-path"):
        _fulfill(
            held[0],
            {"detail": {"error": {"code": "FILE_NOT_FOUND", "message": "Old load failed"}}},
            status=404,
        )
    page.wait_for_timeout(300)  # Time for the page to handle the late answer.
    expect(page.locator("#study-load-error")).to_be_hidden()
    expect(page.locator("#study-name")).to_have_value("Second Study")


def test_file_load_without_connection_shows_error(
    page: Page, app_server: SimpleNamespace
) -> None:
    page.route("**/api/v1/study/parse-text", lambda route: route.abort())
    _open(page, app_server)
    page.locator("#study-name").fill("Keep This Study")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Load from File").click()
    chooser.value.set_files(
        {"name": "study.yaml", "mimeType": "application/yaml", "buffer": b"metadata: {}"}
    )

    expect(page.get_by_role("alert")).not_to_be_empty()
    expect(page.locator("#study-name")).to_have_value("Keep This Study")


def test_reset_clears_load_error(page: Page, app_server: SimpleNamespace) -> None:
    page.route(
        "**/api/v1/study/parse-path",
        lambda route: _fulfill(
            route,
            {"detail": {"error": {"code": "FILE_NOT_FOUND", "message": "Not found"}}},
            status=404,
        ),
    )
    _open(page, app_server)
    page.locator("#study-path").fill("missing.yaml")
    with page.expect_response("**/api/v1/study/parse-path"):
        page.get_by_role("button", name="Load from Path").click()
    expect(page.locator("#study-load-error")).to_be_visible()

    page.get_by_role("button", name="Reset Form").click()

    expect(page.locator("#study-load-error")).to_be_hidden()


def test_loading_controls_do_not_validate_form(
    page: Page, app_server: SimpleNamespace
) -> None:
    validations: list[dict[str, Any]] = []

    def validate(route: Any) -> None:
        validations.append(route.request.post_data_json)
        _fulfill(route, _valid_response())

    page.route("**/api/v1/study/validate-form", validate)
    _open(page, app_server)
    page.locator("#study-path").fill("examples/study.yaml")
    page.locator("details.swr-details").locator("summary").click()
    page.locator("#study-yaml").fill("metadata:\n  name: Study\n")
    page.wait_for_timeout(600)

    assert validations == []


def test_new_form_sends_defaults_and_no_target(page: Page, app_server: SimpleNamespace) -> None:
    captured: list[dict[str, Any]] = []

    def validate(route: Any) -> None:
        captured.append(route.request.post_data_json)
        _fulfill(route, _valid_response())

    page.route("**/api/v1/study/validate-form", validate)
    _open(page, app_server)
    page.locator("#study-name").fill("New Study")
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
    _load_yaml(page, yaml_content)

    def preview(route: Any) -> None:
        preview_requests.append(route.request.post_data_json)
        _fulfill(route, _preview_response())

    def execute(route: Any) -> None:
        execute_requests.append(route.request.post_data_json)
        _fulfill(
            route,
            _run_response(state="completed", batches_completed=8, progress_percentage=100.0),
            status=201,
        )

    page.route("**/api/v1/study/preview", preview)
    page.route("**/api/v1/runs", execute)
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/runs"):
        page.get_by_role("button", name="Execute Study").click()

    for request in (preview_requests[-1], execute_requests[-1]):
        assert request["source_yaml"] == yaml_content
        assert request["allocation_policy_values"] == [0.0, 1.0]
        assert request["withdrawal_policy_type"] == "Part49WithdrawalPolicy"
        assert "data_dir" not in request
        assert "dataset_identifier" not in request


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
    job = _run_response(
        uuid="slow-start",
        state="completed",
        batches_completed=8,
        progress_percentage=100.0,
    )
    _open(page, app_server)
    page.route(
        "**/api/v1/study/preview", lambda route: _fulfill(route, _preview_response())
    )
    page.route("**/api/v1/runs", lambda route: held.append(route))
    _load_yaml(page, "study")
    page.get_by_role("button", name="Preview Study Plan").click()
    with page.expect_request("**/api/v1/runs"):
        page.get_by_role("button", name="Execute Study").click()
    page.locator("#study-name").fill("Edited while starting")
    with page.expect_response("**/api/v1/runs"):
        _fulfill(held[0], job, status=201)

    expect(page.locator("#exec-job-id")).to_have_text("slow-start")
    expect(page.locator("#exec-run-link")).to_have_attribute("href", "/runs/slow-start")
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
    sent = request.value.post_data_json
    assert sent is not None
    assert sent["name"] == name


def test_failed_validation_request_is_shown(page: Page, app_server: SimpleNamespace) -> None:
    page.route("**/api/v1/study/validate-form", lambda route: route.abort())
    _open(page, app_server)
    page.locator("#study-name").fill("Study")

    expect(page.locator("#validation-errors")).to_be_visible()
    expect(page.locator("#validation-status")).to_contain_text("Invalid")


def test_a_stopped_service_does_not_make_the_study_invalid(
    page: Page, app_server: SimpleNamespace
) -> None:
    message = "fbf-api does not answer.\nTo start it: fbf-api serve"
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(
            route,
            {"detail": {"error": {"code": "service_unavailable", "message": message}}},
            503,
        ),
    )
    _open(page, app_server)
    page.locator("#study-name").fill("Study")

    expect(page.locator("#validation-status")).to_contain_text("Could not validate")
    expect(page.locator("#validation-errors")).to_contain_text("To start it: fbf-api serve")


def test_a_slow_answer_of_an_old_run_does_not_stop_following_a_new_one(
    page: Page, app_server: SimpleNamespace
) -> None:
    old, new = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    held: list[Any] = []
    _open(page, app_server)
    page.route(f"**/api/v1/runs/{old}", lambda route: held.append(route))
    page.route(
        f"**/api/v1/runs/{new}",
        lambda route: _fulfill(route, _run_response(uuid=new, state="completed")),
    )
    follow = "uuid => { activeRunUuid = uuid; startPolling(uuid); }"
    with page.expect_request(f"**/api/v1/runs/{old}"):
        page.evaluate(follow, old)
    page.evaluate(follow, new)

    expect(page.locator("#exec-status")).to_have_text("completed")
    held[0].abort()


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


def test_form_has_no_data_directory_field(page: Page, app_server: SimpleNamespace) -> None:
    _open(page, app_server)
    expect(page.locator("#study-data-dir")).to_have_count(0)
    expect(page.locator("#data-dir-error")).to_have_count(0)


@pytest.mark.parametrize(
    ("batches", "workers", "batch_bytes", "expected_memory", "expected_batches"),
    [
        (4, 3, 8 * 1024 * 1024, "24.0 MiB (3 workers, 8.0 MiB each)", "In 4 batches"),
        (1, 8, 1024 * 1024, "1.0 MiB", "In one batch"),
    ],
)
def test_preview_shows_memory_and_batch_count(
    page: Page,
    app_server: SimpleNamespace,
    fake_service: FakeService,
    batches: int,
    workers: int,
    batch_bytes: int,
    expected_memory: str,
    expected_batches: str,
) -> None:
    fake_service.answer(
        "POST",
        "/estimates",
        {
            "study_name": "Preview Study",
            "simulations": 100,
            "run_bytes": batch_bytes * batches,
            "batch_units": 25,
            "batch_bytes": batch_bytes,
            "batches": batches,
            "workers": workers,
        },
    )
    _open(page, app_server)
    page.locator("#study-name").fill("Preview Study")
    page.locator("#allocation-type").select_option("ConstantAllocationPolicy")
    page.locator("#withdrawal-type").select_option("FixedRealWithdrawalPolicy")

    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()

    expect(page.locator("#preview-memory")).to_have_text(expected_memory)
    expect(page.locator("#preview-batches")).to_have_text(expected_batches)


def test_execute_follows_the_run_and_links_to_run_and_results(
    page: Page, app_server: SimpleNamespace
) -> None:
    run_id = "22222222-2222-4222-8222-222222222222"
    posted: list[dict[str, Any]] = []
    _open(page, app_server)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    page.route(
        "**/api/v1/study/preview",
        lambda route: _fulfill(route, _preview_response()),
    )

    def execute(route: Any) -> None:
        posted.append(route.request.post_data_json)
        _fulfill(
            route,
            _run_response(
                uuid=run_id,
                state="queued",
                batches_total=4,
                batches_completed=1,
                progress_percentage=25.0,
            ),
            status=201,
        )

    page.route("**/api/v1/runs", execute)
    page.route(
        f"**/api/v1/runs/{run_id}",
        lambda route: _fulfill(
            route,
            _run_response(
                uuid=run_id,
                state="completed",
                batches_total=4,
                batches_completed=4,
                progress_percentage=100.0,
            ),
        ),
    )

    page.locator("#study-name").fill("Followed Study")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/runs") as response_info:
        page.get_by_role("button", name="Execute Study").click()
    assert response_info.value.status == 201

    expect(page.locator("#exec-job-id")).to_have_text(run_id)
    expect(page.locator("#exec-run-link")).to_have_attribute("href", f"/runs/{run_id}")
    expect(page.locator("#exec-status")).to_have_text("completed", timeout=5000)
    expect(page.locator("#exec-results-link")).to_have_attribute(
        "href", f"/results/{run_id}"
    )
    expect(page.locator("#exec-results-link")).to_be_visible()
    assert posted[-1]["name"] == "Followed Study"
    assert "data_dir" not in posted[-1]
    assert "dataset_identifier" not in posted[-1]


def test_a_failed_poll_shows_a_message_and_the_execute_button_is_released(
    page: Page, app_server: SimpleNamespace
) -> None:
    run_id = "33333333-3333-4333-8333-333333333333"
    _open(page, app_server)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    page.route(
        "**/api/v1/study/preview",
        lambda route: _fulfill(route, _preview_response()),
    )
    page.route(
        "**/api/v1/runs",
        lambda route: _fulfill(
            route,
            _run_response(uuid=run_id, state="running"),
            status=201,
        ),
    )
    page.route(
        f"**/api/v1/runs/{run_id}",
        lambda route: route.fulfill(
            status=404,
            content_type="application/json",
            body=json.dumps(
                {"detail": {"error": {"code": "not_found", "message": "Run is gone"}}}
            ),
        ),
    )
    page.locator("#study-name").fill("Poll failure")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    page.get_by_role("button", name="Execute Study").click()

    expect(page.locator("#exec-poll-error")).to_contain_text("Run is gone", timeout=5000)
    expect(page.locator("#execute-btn")).to_be_enabled(timeout=5000)


def test_cancel_uses_the_run_cancel_route(
    page: Page, app_server: SimpleNamespace
) -> None:
    run_id = "44444444-4444-4444-8444-444444444444"
    cancelled: list[str] = []
    _open(page, app_server)
    page.route(
        "**/api/v1/study/validate-form",
        lambda route: _fulfill(route, _valid_response()),
    )
    page.route(
        "**/api/v1/study/preview",
        lambda route: _fulfill(route, _preview_response()),
    )
    page.route(
        "**/api/v1/runs",
        lambda route: _fulfill(
            route,
            _run_response(uuid=run_id, state="running", batches_total=2,
                          batches_completed=1, progress_percentage=50.0),
            status=201,
        ),
    )
    page.route(
        f"**/api/v1/runs/{run_id}",
        lambda route: _fulfill(
            route,
            _run_response(uuid=run_id, state="running", batches_total=2,
                          batches_completed=1, progress_percentage=50.0),
        ),
    )

    def cancel(route: Any) -> None:
        cancelled.append(route.request.url)
        _fulfill(route, _run_response(uuid=run_id, state="cancelled"))

    page.route(f"**/api/v1/runs/{run_id}/cancel", cancel)
    page.locator("#study-name").fill("Cancel Study")
    with page.expect_response("**/api/v1/study/validate-form"):
        page.get_by_role("button", name="Validate Configuration").click()
    expect(page.locator("#preview-btn")).to_be_enabled()
    with page.expect_response("**/api/v1/study/preview"):
        page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#execute-btn")).to_be_enabled()
    page.get_by_role("button", name="Execute Study").click()
    expect(page.locator("#exec-cancel-btn")).to_be_visible()
    page.locator("#exec-cancel-btn").click()
    expect(page.locator("#exec-status")).to_have_text("cancelled", timeout=5000)
    assert cancelled
    assert cancelled[0].endswith(f"/api/v1/runs/{run_id}/cancel")


def test_a_sent_study_warns_when_there_is_no_supervisor(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/health", {"supervisor_running": False})
    page.route(
        "**/api/v1/study/validate-form", lambda route: _fulfill(route, _valid_response())
    )
    page.route("**/api/v1/study/preview", lambda route: _fulfill(route, _preview_response()))
    page.route(
        "**/api/v1/runs", lambda route: _fulfill(route, _run_response(state="queued"), status=201)
    )
    _open(page, app_server)
    page.locator("#study-name").fill("Waiting Study")
    page.get_by_role("button", name="Validate Configuration").click()
    page.get_by_role("button", name="Preview Study Plan").click()
    expect(page.locator("#supervisor-warning")).to_be_hidden()
    page.get_by_role("button", name="Execute Study").click()

    expect(page.locator("#supervisor-warning")).to_contain_text("No supervisor is running")
