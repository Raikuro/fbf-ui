"""Playwright browser tests for the runs board and run detail page."""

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
RUN_ID = "11111111-1111-4111-8111-111111111111"
SECOND_RUN_ID = "22222222-2222-4222-8222-222222222222"
THIRD_RUN_ID = "33333333-3333-4333-8333-333333333333"
FOURTH_RUN_ID = "44444444-4444-4444-8444-444444444444"
FIFTH_RUN_ID = "55555555-5555-4555-8555-555555555555"
SIXTH_RUN_ID = "66666666-6666-4666-8666-666666666666"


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
        "study_name": "Board study",
        "state": "queued",
        "units": 16,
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


def _page(runs: list[dict[str, Any]], next_run: str | None = None) -> dict[str, Any]:
    return {"runs": runs, "next": next_run}


def _open(page: Page, app_server: SimpleNamespace, path: str = "/runs") -> None:
    page.goto(f"{app_server.url}{path}")


def _row(page: Page, uuid: str = RUN_ID) -> Any:
    return page.locator(f'#runs-body tr[data-run-id="{uuid}"]')


def _hold_first(page: Page, url: str) -> list[Any]:
    """Hold the next request to ``url`` and let the others pass."""
    held: list[Any] = []

    def handle(route: Any) -> None:
        if held:
            route.continue_()
        else:
            held.append(route)

    page.route(url, handle)
    return held


def _advance(page: Page, milliseconds: int = 3000) -> None:
    page.clock.run_for(milliseconds)


def test_board_shows_exact_actions_for_all_six_run_states(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    states = [
        ("queued", RUN_ID, ["Pause", "Cancel"]),
        ("running", SECOND_RUN_ID, ["Pause", "Cancel"]),
        ("paused", THIRD_RUN_ID, ["Resume", "Cancel"]),
        ("completed", FOURTH_RUN_ID, ["Delete", "View results"]),
        ("failed", FIFTH_RUN_ID, ["Resume", "Delete"]),
        ("cancelled", SIXTH_RUN_ID, ["Delete"]),
    ]
    fake_service.answer(
        "GET",
        "/runs",
        _page([_run(uuid=uuid, state=state) for state, uuid, _ in states]),
    )

    _open(page, app_server)

    for state, uuid, actions in states:
        row = _row(page, uuid)
        expect(row).to_have_count(1)
        expect(row.locator("td").nth(1)).to_have_text(state)
        visible_actions = row.locator("button:visible").all_text_contents()
        visible_actions.extend(
            row.locator('a[data-action="view"]:visible').all_text_contents()
        )
        assert visible_actions == actions


def test_new_run_appears_on_board_without_reload(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([]))
    fake_service.answer("GET", "/runs", _page([_run()]))
    page.clock.install()
    _open(page, app_server)
    expect(page.locator("#runs-empty")).to_be_visible()

    _advance(page)

    expect(_row(page)).to_be_visible()
    expect(page).to_have_url(f"{app_server.url}/runs")


def test_board_refreshes_state_progress_and_results_link(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run()]))
    fake_service.answer(
        "GET",
        "/runs",
        _page([_run(state="running", batches_completed=4, progress_percentage=50.0)]),
    )
    fake_service.answer(
        "GET",
        "/runs",
        _page(
            [
                _run(
                    state="completed",
                    batches_completed=8,
                    progress_percentage=100.0,
                    started_at="2026-12-29T10:00:01+00:00",
                    finished_at="2026-12-29T10:01:00+00:00",
                )
            ]
        ),
    )
    page.clock.install()
    _open(page, app_server)
    row = _row(page)
    expect(row.locator("td").nth(1)).to_have_text("queued")
    expect(row.locator("td").nth(2)).to_have_text("0.0%")

    _advance(page)

    expect(row.locator("td").nth(1)).to_have_text("running")
    expect(row.locator("td").nth(2)).to_have_text("50.0%")

    _advance(page)

    expect(row.locator("td").nth(1)).to_have_text("completed")
    expect(row.locator("td").nth(2)).to_have_text("100.0%")
    expect(row.locator('a[data-action="view"]')).to_have_attribute(
        "href", f"/results/{RUN_ID}"
    )
    expect(page).to_have_url(f"{app_server.url}/runs")


def test_failed_run_error_is_text_not_markup(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    error = '<img src=x onerror="alert(1)">'
    fake_service.answer("GET", "/runs", _page([_run(state="failed", error=error)]))

    _open(page, app_server)

    expect(_row(page).locator(".run-row-error")).to_have_text(error)
    expect(_row(page).locator(".run-row-error img")).to_have_count(0)


def test_pause_then_resume_from_board(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    fake_service.answer("GET", "/runs", _page([_run(state="paused")]))
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    fake_service.answer("POST", f"/runs/{RUN_ID}/pause", _run(state="paused"))
    fake_service.answer("POST", f"/runs/{RUN_ID}/resume", _run(state="running"))
    _open(page, app_server)
    row = _row(page)

    with page.expect_request(f"**/api/v1/runs/{RUN_ID}/pause") as paused:
        row.locator('[data-action="pause"]').click()
    expect(row.locator("td").nth(1)).to_have_text("paused")
    with page.expect_request(f"**/api/v1/runs/{RUN_ID}/resume") as resumed:
        row.locator('[data-action="resume"]').click()
    expect(row.locator("td").nth(1)).to_have_text("running")

    assert paused.value.method == "POST"
    assert resumed.value.method == "POST"
    assert [
        (request.method, request.path)
        for request in fake_service.requests
        if request.method == "POST"
    ] == [
        ("POST", f"/runs/{RUN_ID}/pause"),
        ("POST", f"/runs/{RUN_ID}/resume"),
    ]


def test_cancel_confirmation_dismisses_or_sends_one_request(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    fake_service.answer("GET", "/runs", _page([_run(state="cancelled")]))
    fake_service.answer("POST", f"/runs/{RUN_ID}/cancel", _run(state="cancelled"))
    _open(page, app_server)
    row = _row(page)
    page.once("dialog", lambda dialog: dialog.dismiss())
    row.locator('[data-action="cancel"]').click()
    assert not [
        request for request in fake_service.requests if request.method == "POST"
    ]

    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(f"**/api/v1/runs/{RUN_ID}/cancel") as response:
        row.locator('[data-action="cancel"]').click()
    assert response.value.request.method == "POST"
    assert [
        item.path for item in fake_service.requests if item.method == "POST"
    ] == [f"/runs/{RUN_ID}/cancel"]


def test_refused_action_message_survives_a_refresh(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    fake_service.answer(
        "POST",
        f"/runs/{RUN_ID}/pause",
        {"error": {"code": "RUN_NOT_ALLOWED", "message": "Pause was refused"}},
        409,
    )
    page.clock.install()
    _open(page, app_server)
    _row(page).locator('[data-action="pause"]').click()
    expect(page.locator("#runs-action-error")).to_have_text("Pause was refused")

    _advance(page)

    expect(page.locator("#runs-action-error")).to_have_text("Pause was refused")
    expect(_row(page).locator("td").nth(1)).to_have_text("running")


def test_list_failure_keeps_rows_and_clears_message_after_recovery(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run()]))
    fake_service.answer(
        "GET",
        "/runs",
        {"error": {"code": "SERVICE_UNAVAILABLE", "message": "Service unavailable"}},
        503,
    )
    fake_service.answer("GET", "/runs", _page([_run()]))
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()

    _advance(page)

    expect(_row(page)).to_be_visible()
    expect(page.locator("#runs-error")).to_have_text("Service unavailable")
    _advance(page, 5000)
    expect(page.locator("#runs-error")).to_be_hidden()
    expect(_row(page)).to_be_visible()


def test_initial_list_failure_recovers_and_shows_board(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer(
        "GET",
        "/runs",
        {"error": {"code": "SERVICE_UNAVAILABLE", "message": "Service unavailable"}},
        503,
    )
    fake_service.answer("GET", "/runs", _page([_run()]))
    page.clock.install()
    _open(page, app_server)
    expect(page.locator("#runs-error")).to_have_text("Service unavailable")

    _advance(page, 5000)

    expect(_row(page)).to_be_visible()
    expect(page.locator("#runs-error")).to_be_hidden()


def test_load_more_rows_survive_refresh_and_second_page_updates(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    cursor = SIXTH_RUN_ID
    fake_service.answer(
        "GET", "/runs", _page([_run(uuid=RUN_ID)], next_run=cursor)
    )
    query = {"limit": "50", "before": cursor}
    fake_service.answer_query(
        "GET",
        "/runs",
        query,
        _page([_run(uuid=SECOND_RUN_ID, study_name="Second page")]),
    )
    fake_service.answer_query(
        "GET",
        "/runs",
        query,
        _page(
            [
                _run(
                    uuid=SECOND_RUN_ID,
                    study_name="Second page",
                    state="running",
                    batches_completed=3,
                    progress_percentage=37.5,
                )
            ]
        ),
    )
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()

    page.get_by_role("button", name="Load more").click()

    expect(_row(page, SECOND_RUN_ID)).to_be_visible()
    _advance(page)

    expect(_row(page, RUN_ID)).to_be_visible()
    expect(_row(page, SECOND_RUN_ID).locator("td").nth(1)).to_have_text("running")
    expect(_row(page, SECOND_RUN_ID).locator("td").nth(2)).to_have_text("37.5%")


def test_keyboard_focus_stays_on_action_button_after_refresh(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    page.clock.install()
    _open(page, app_server)
    button = _row(page).locator('[data-action="pause"]')
    button.focus()
    expect(button).to_be_focused()

    _advance(page)

    expect(button).to_be_focused()


@pytest.mark.parametrize("state", ["completed", "failed"])
def test_keyboard_focus_stays_on_the_delete_button_after_refresh(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, state: str
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state=state)]))
    page.clock.install()
    _open(page, app_server)
    button = _row(page).locator('[data-action="delete"]')
    button.focus()

    with page.expect_response("**/api/v1/runs"):
        _advance(page)
    with page.expect_response("**/api/v1/runs"):
        _advance(page)
    expect(button).to_be_focused()


def test_duration_text_for_runs_with_different_elapsed_times(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    runs = [
        _run(
            uuid=RUN_ID,
            state="completed",
            study_name="45 seconds",
            started_at="2026-12-29T10:00:00+00:00",
            finished_at="2026-12-29T10:00:45+00:00",
        ),
        _run(
            uuid=SECOND_RUN_ID,
            state="completed",
            study_name="3 minutes",
            started_at="2026-12-29T10:00:00+00:00",
            finished_at="2026-12-29T10:03:05+00:00",
        ),
        _run(
            uuid=THIRD_RUN_ID,
            state="completed",
            study_name="2 hours",
            started_at="2026-12-29T10:00:00+00:00",
            finished_at="2026-12-29T12:04:00+00:00",
        ),
        _run(uuid=FOURTH_RUN_ID, state="queued", study_name="Not started"),
    ]
    fake_service.answer("GET", "/runs", _page(runs))

    _open(page, app_server)

    assert [_row(page, uuid).locator("td").nth(5).inner_text() for uuid in (
        RUN_ID,
        SECOND_RUN_ID,
        THIRD_RUN_ID,
        FOURTH_RUN_ID,
    )] == ["45 s", "3 min 05 s", "2 h 04 min", "-"]


def test_empty_list_shows_message_without_table(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([]))

    _open(page, app_server)

    expect(page.locator("#runs-empty")).to_be_visible()
    expect(page.locator("#runs-table")).to_be_hidden()


def test_board_does_not_overflow_at_mobile_width(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run()]))
    page.set_viewport_size({"width": 375, "height": 800})

    _open(page, app_server)

    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def test_detail_page_pauses_and_resumes_run(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", f"/runs/{RUN_ID}", _run(state="running"))
    fake_service.answer("POST", f"/runs/{RUN_ID}/pause", _run(state="paused"))
    fake_service.answer("POST", f"/runs/{RUN_ID}/resume", _run(state="running"))
    _open(page, app_server, f"/runs/{RUN_ID}")
    expect(page.locator("#run-metadata")).to_contain_text("running")

    with page.expect_request(f"**/api/v1/runs/{RUN_ID}/pause") as paused:
        page.locator("#pause-run-btn").click()
    expect(page.locator("#run-metadata")).to_contain_text("paused")
    with page.expect_request(f"**/api/v1/runs/{RUN_ID}/resume") as resumed:
        page.locator("#resume-run-btn").click()
    expect(page.locator("#run-metadata")).to_contain_text("running")

    assert paused.value.method == "POST"
    assert resumed.value.method == "POST"
    assert [
        (request.method, request.path)
        for request in fake_service.requests
        if request.method == "POST"
    ] == [
        ("POST", f"/runs/{RUN_ID}/pause"),
        ("POST", f"/runs/{RUN_ID}/resume"),
    ]


def test_detail_page_follows_resumed_failed_run_to_completion(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", f"/runs/{RUN_ID}", _run(state="failed"))
    fake_service.answer(
        "GET",
        f"/runs/{RUN_ID}",
        _run(state="running", batches_completed=4, progress_percentage=50.0),
    )
    fake_service.answer(
        "GET",
        f"/runs/{RUN_ID}",
        _run(
            state="completed",
            batches_completed=8,
            progress_percentage=100.0,
            started_at="2026-12-29T10:00:01+00:00",
            finished_at="2026-12-29T10:01:00+00:00",
        ),
    )
    fake_service.answer("POST", f"/runs/{RUN_ID}/resume", _run(state="running"))
    page.clock.install()
    _open(page, app_server, f"/runs/{RUN_ID}")
    expect(page.locator("#resume-run-btn")).to_be_visible()

    with page.expect_request(f"**/api/v1/runs/{RUN_ID}/resume") as resumed:
        page.locator("#resume-run-btn").click()
    expect(page.locator("#run-metadata")).to_contain_text("running")
    _advance(page, 1000)
    expect(page.locator("#run-metadata")).to_contain_text("completed")
    expect(page.locator("#results-link")).to_be_visible()
    expect(page.locator("#results-link")).to_have_attribute(
        "href", f"/results/{RUN_ID}"
    )

    assert resumed.value.method == "POST"
    assert [
        (request.method, request.path)
        for request in fake_service.requests
        if request.method == "POST"
    ] == [("POST", f"/runs/{RUN_ID}/resume")]


def test_stale_list_answer_does_not_undo_cancel(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer(
        "GET", "/runs", _page([_run(state="running")], next_run=SECOND_RUN_ID)
    )
    fake_service.answer(
        "GET", "/runs", _page([_run(state="cancelled")], next_run=SECOND_RUN_ID)
    )
    fake_service.answer_query(
        "GET",
        "/runs",
        {"limit": "50", "before": SECOND_RUN_ID},
        _page([]),
    )
    fake_service.answer("POST", f"/runs/{RUN_ID}/cancel", _run(state="cancelled"))
    held: list[Any] = []
    list_requests = 0

    def hold_second_list(route: Any) -> None:
        nonlocal list_requests
        list_requests += 1
        if list_requests >= 2:  # a later answer must not repair the board
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/v1/runs", hold_second_list)
    page.clock.install()
    _open(page, app_server)
    row = _row(page)
    expect(row.locator("td").nth(1)).to_have_text("running")
    with page.expect_request(
        lambda request: request.url.endswith("/api/v1/runs")
    ):
        page.get_by_role("button", name="Load more").click()
    assert len(held) == 1

    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(f"**/api/v1/runs/{RUN_ID}/cancel"):
        row.locator('[data-action="cancel"]').click()
    expect(row.locator("td").nth(1)).to_have_text("cancelled")
    with page.expect_request(
        lambda request: request.url.endswith("/api/v1/runs")
    ):
        held[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(_page([_run(state="running")], next_run=SECOND_RUN_ID)),
        )
        page.clock.run_for(0)
    expect(row.locator("td").nth(1)).to_have_text("cancelled")

    assert [
        (request.method, request.path)
        for request in fake_service.requests
        if request.method == "POST"
    ] == [("POST", f"/runs/{RUN_ID}/cancel")]


def test_new_run_is_first_and_a_removed_one_goes_away(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(), _run(uuid=SECOND_RUN_ID)]))
    fake_service.answer("GET", "/runs", _page([_run(uuid=THIRD_RUN_ID), _run()]))
    page.clock.install()
    _open(page, app_server)
    expect(_row(page, SECOND_RUN_ID)).to_be_visible()

    _advance(page)

    expect(_row(page, THIRD_RUN_ID)).to_be_visible()
    uuids = page.locator("#runs-body tr").evaluate_all("rows => rows.map(r => r.dataset.runId)")
    assert uuids == [THIRD_RUN_ID, RUN_ID]


def test_load_more_during_a_refresh_is_not_lost(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    first = _page([_run()], next_run=RUN_ID)
    fake_service.answer("GET", "/runs", first)
    fake_service.answer_query(
        "GET", "/runs", {"limit": "50", "before": RUN_ID}, _page([_run(uuid=SECOND_RUN_ID)])
    )
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()
    held = _hold_first(page, "**/api/v1/runs")
    with page.expect_request("**/api/v1/runs"):
        _advance(page)

    page.get_by_role("button", name="Load more").click()
    held[0].fulfill(json=first)
    expect(page.locator("#runs-load-more")).to_have_text("Loading...")
    with page.expect_response("**/api/v1/runs?before=*"):
        _advance(page, 100)

    expect(_row(page, SECOND_RUN_ID)).to_be_visible()


def test_detail_page_goes_on_after_a_poll_that_was_open_during_an_action(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    path = f"/runs/{RUN_ID}"
    fake_service.answer("GET", path, _run(state="running"))
    fake_service.answer("GET", path, _run(state="completed"))
    fake_service.answer("POST", f"{path}/pause", _run(state="paused"))
    page.clock.install()
    _open(page, app_server, path)
    expect(page.locator("#pause-run-btn")).to_be_visible()
    held = _hold_first(page, f"**/api/v1{path}")
    with page.expect_request(f"**/api/v1{path}"):
        _advance(page, 1000)

    page.locator("#pause-run-btn").click()
    expect(page.locator("#resume-run-btn")).to_be_visible()
    _advance(page, 1000)  # this poll finds the held request open
    with page.expect_response(f"**/api/v1{path}"):
        held[0].fulfill(json=_run(state="running"))
    expect(page.locator("#resume-run-btn")).to_be_visible()

    _advance(page, 1000)
    expect(page.locator("#results-link")).to_be_visible()


def test_started_and_duration_of_a_running_run(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    started = "2026-12-29T10:05:30+00:00"
    fake_service.answer("GET", "/runs", _page([_run(state="running", started_at=started)]))
    page.clock.set_fixed_time("2026-12-29T10:07:00+00:00")
    _open(page, app_server)

    expect(_row(page).locator("td").nth(4)).to_contain_text(":05:30")
    expect(_row(page).locator("td").nth(5)).to_have_text("1 min 30 s")


def test_long_error_is_limited_to_three_lines(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="failed", error="word " * 400)]))
    _open(page, app_server)

    box = _row(page).locator(".run-row-error").bounding_box()
    assert box is not None
    assert 0 < box["height"] < 100


@pytest.mark.parametrize("path", ["/runs", f"/runs/{RUN_ID}"])
def test_focus_goes_to_the_next_action(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, path: str
) -> None:
    running, paused, completed = (
        _run(state=state) for state in ("running", "paused", "completed")
    )
    for run in (running, paused, completed):
        fake_service.answer("GET", path, _page([run]) if path == "/runs" else run)
    fake_service.answer("POST", f"/runs/{RUN_ID}/pause", paused)
    page.clock.install()
    _open(page, app_server, path)

    page.get_by_role("button", name="Pause").press("Enter")
    expect(page.get_by_role("button", name="Resume")).to_be_focused()
    _advance(page)
    _advance(page)
    expect(page.get_by_role("link", name="View results")).to_be_focused()


def test_buttons_are_disabled_while_an_action_is_sent(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="running")]))
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()
    held = _hold_first(page, f"**/api/v1/runs/{RUN_ID}/pause")
    _row(page).locator('[data-action="pause"]').click()

    with page.expect_response("**/api/v1/runs"):
        _advance(page)
    for action in ("pause", "cancel"):
        expect(_row(page).locator(f'[data-action="{action}"]')).to_be_disabled()
    held[0].fulfill(json=_run(state="running"))
    expect(_row(page).locator('[data-action="pause"]')).to_be_enabled()


def test_hidden_tab_does_not_request_until_it_is_visible(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run()]))
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()
    set_hidden = """hidden => {
        Object.defineProperty(document, 'hidden', { value: hidden, configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
    }"""
    page.evaluate(set_hidden, True)
    _advance(page, 4000)
    before = len(fake_service.requests)
    _advance(page, 30_000)
    assert len(fake_service.requests) == before

    with page.expect_response("**/api/v1/runs"):
        page.evaluate(set_hidden, False)


def test_detail_page_cancels_after_asking_and_shows_a_refusal(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    path = f"/runs/{RUN_ID}"
    fake_service.answer("GET", path, _run(state="running"))
    fake_service.refuse("POST", f"{path}/cancel", 409, "Cancel was refused")
    fake_service.answer("POST", f"{path}/cancel", _run(state="cancelled"))
    _open(page, app_server, path)
    button = page.locator("#cancel-run-btn")

    page.once("dialog", lambda dialog: dialog.dismiss())
    button.click()
    assert [item for item in fake_service.requests if item.method == "POST"] == []

    page.once("dialog", lambda dialog: dialog.accept())
    button.click()
    expect(page.locator("#run-action-error")).to_have_text("Cancel was refused")
    expect(button).to_be_enabled()

    page.once("dialog", lambda dialog: dialog.accept())
    button.click()
    expect(page.locator("#run-metadata")).to_contain_text("cancelled")
    expect(button).to_be_hidden()


@pytest.mark.parametrize(
    "path", [
        "/runs",
        f"/runs/{RUN_ID}",
        f"/results/{RUN_ID}",
        f"/optimize?run={RUN_ID}&target=0.95",
    ],
)
def test_a_run_that_should_advance_warns_while_there_is_no_supervisor(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, path: str
) -> None:
    waiting = _run(state="running")
    fake_service.answer("GET", "/runs", _page([waiting]))
    fake_service.answer("GET", f"/runs/{RUN_ID}", waiting)
    # The page asks first, for the version of Core that it shows.
    fake_service.answer("GET", "/health", {"supervisor_running": False})
    fake_service.answer("GET", "/health", {"supervisor_running": False})
    fake_service.answer("GET", "/health", {"supervisor_running": True})
    page.clock.install()
    _open(page, app_server, path)
    warning = page.locator("#supervisor-warning")

    expect(warning).to_contain_text("Start it with: fbf-api work")
    expect(warning).to_be_visible()

    with page.expect_response("**/api/v1/supervisor"):
        _advance(page, 5000)
    expect(warning).to_have_text("")


@pytest.mark.parametrize("path", [f"/runs/{RUN_ID}", f"/optimize?run={RUN_ID}&target=0.95"])
def test_the_warning_goes_away_with_a_run_that_was_deleted(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, path: str
) -> None:
    fake_service.answer("GET", f"/runs/{RUN_ID}", _run(state="running"))
    fake_service.refuse("GET", f"/runs/{RUN_ID}", 404, "run not found")
    fake_service.answer("GET", "/health", {"supervisor_running": False})
    page.clock.install()
    _open(page, app_server, path)
    warning = page.locator("#supervisor-warning")
    expect(warning).to_contain_text("No supervisor is running")

    with page.expect_response(lambda answer: answer.status == 404):
        _advance(page)
    expect(warning).to_have_text("")
    _advance(page, 10_000)
    expect(warning).to_have_text("")


def test_a_board_without_waiting_runs_does_not_ask_for_the_supervisor(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="paused")]))
    fake_service.answer("GET", "/health", {"supervisor_running": False})
    _open(page, app_server)

    expect(_row(page)).to_be_visible()
    expect(page.locator("#supervisor-warning")).to_have_text("")
    # Only the page itself asks, for the version of Core that it shows.
    assert [request.path for request in fake_service.requests].count("/health") == 1

def test_delete_button_appears_on_board_only_for_ended_runs(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    states = {
        "queued": RUN_ID,
        "running": SECOND_RUN_ID,
        "paused": THIRD_RUN_ID,
        "completed": FOURTH_RUN_ID,
        "failed": FIFTH_RUN_ID,
        "cancelled": SIXTH_RUN_ID,
    }
    ended = {"completed", "failed", "cancelled"}
    fake_service.answer(
        "GET",
        "/runs",
        _page([_run(uuid=uuid, state=state, study_name=state + " study")
               for state, uuid in states.items()]),
    )

    _open(page, app_server)

    for state, uuid in states.items():
        button = _row(page, uuid).locator('[data-action="delete"]')
        if state in ended:
            expect(button).to_be_visible()
            expect(button).to_have_attribute("aria-label", "Delete " + state + " study")
        else:
            expect(button).to_be_hidden()


@pytest.mark.parametrize(
    ("state", "visible"),
    [
        ("queued", False),
        ("running", False),
        ("paused", False),
        ("completed", True),
        ("failed", True),
        ("cancelled", True),
    ],
)
def test_delete_button_appears_on_detail_only_for_ended_runs(
    page: Page,
    app_server: SimpleNamespace,
    fake_service: FakeService,
    state: str,
    visible: bool,
) -> None:
    fake_service.answer("GET", f"/runs/{RUN_ID}", _run(state=state))

    _open(page, app_server, f"/runs/{RUN_ID}")

    button = page.locator("#delete-run-btn")
    if visible:
        expect(button).to_be_visible()
    else:
        expect(button).to_be_hidden()


@pytest.mark.parametrize("path", ["/runs", f"/runs/{RUN_ID}"])
def test_delete_confirmation_refusal_sends_nothing(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, path: str
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="completed")]))
    fake_service.answer("GET", f"/runs/{RUN_ID}", _run(state="completed"))
    _open(page, app_server, path)
    if path == "/runs":
        button = _row(page).locator('[data-action="delete"]')
    else:
        button = page.locator("#delete-run-btn")

    page.once("dialog", lambda dialog: dialog.dismiss())
    button.click()
    page.wait_for_timeout(100)

    assert [r for r in fake_service.requests if r.method == "DELETE"] == []


def test_delete_from_board_removes_row_and_focuses_next_row(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    second = _run(uuid=SECOND_RUN_ID, study_name="Second", state="failed")
    fake_service.answer(
        "GET", "/runs", _page([_run(state="completed"), second])
    )
    fake_service.answer("GET", "/runs", _page([second]))
    fake_service.answer("DELETE", f"/runs/{RUN_ID}", None, 204)
    _open(page, app_server)
    row = _row(page, RUN_ID)
    button = row.locator('[data-action="delete"]')
    button.focus()

    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(f"**/api/v1/runs/{RUN_ID}") as response:
        button.click()

    assert response.value.request.method == "DELETE"
    expect(_row(page, RUN_ID)).to_have_count(0)
    expect(_row(page, SECOND_RUN_ID).locator("a")).to_be_focused()


def test_delete_last_row_focuses_the_title(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="completed")]))
    fake_service.answer("GET", "/runs", _page([]))
    fake_service.answer("DELETE", f"/runs/{RUN_ID}", None, 204)
    _open(page, app_server)
    button = _row(page, RUN_ID).locator('[data-action="delete"]')
    button.focus()

    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(f"**/api/v1/runs/{RUN_ID}"):
        button.click()

    expect(_row(page, RUN_ID)).to_have_count(0)
    expect(page.locator("#runs-empty")).to_be_visible()
    expect(page.locator("#runs-title")).to_be_focused()


def test_detail_page_delete_returns_to_board(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    path = f"/runs/{RUN_ID}"
    fake_service.answer("GET", path, _run(state="completed"))
    fake_service.answer("DELETE", f"/runs/{RUN_ID}", None, 204)
    fake_service.answer("GET", "/runs", _page([]))
    _open(page, app_server, path)
    button = page.locator("#delete-run-btn")

    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_request(
        lambda request: request.method == "DELETE"
        and request.url.endswith(f"/api/v1/runs/{RUN_ID}")
    ) as request:
        button.click()

    assert request.value.method == "DELETE"
    expect(page).to_have_url(f"{app_server.url}/runs")


def test_detail_page_delete_refusal_shows_message_and_restores_buttons(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    path = f"/runs/{RUN_ID}"
    fake_service.answer("GET", path, _run(state="completed"))
    fake_service.refuse("DELETE", f"/runs/{RUN_ID}", 409, "Delete was refused")
    _open(page, app_server, path)
    button = page.locator("#delete-run-btn")

    page.once("dialog", lambda dialog: dialog.accept())
    button.click()

    expect(page.locator("#run-action-error")).to_have_text("Delete was refused")
    expect(page).to_have_url(f"{app_server.url}{path}")
    expect(button).to_be_enabled()
    expect(button).to_have_text("Delete run")


def test_board_delete_refusal_shows_message_and_keeps_row(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    fake_service.answer("GET", "/runs", _page([_run(state="completed")]))
    fake_service.refuse("DELETE", f"/runs/{RUN_ID}", 409, "The run is still active")
    _open(page, app_server)
    row = _row(page, RUN_ID)

    page.once("dialog", lambda dialog: dialog.accept())
    row.locator('[data-action="delete"]').click()

    expect(page.locator("#runs-action-error")).to_have_text("The run is still active")
    expect(row).to_have_count(1)
    expect(row.locator('[data-action="delete"]')).to_be_enabled()


def test_second_page_404_starts_again_from_the_first_page(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    cursor = SECOND_RUN_ID
    fake_service.answer(
        "GET",
        "/runs",
        _page([_run(uuid=RUN_ID, state="completed")], next_run=cursor),
    )
    query = {"limit": "50", "before": cursor}
    fake_service.answer_query(
        "GET",
        "/runs",
        query,
        {"error": {"code": "RUN_NOT_FOUND", "message": "Unknown run"}},
        404,
    )
    fake_service.answer_query(
        "GET",
        "/runs",
        query,
        _page([_run(uuid=THIRD_RUN_ID, state="completed", study_name="Restarted")]),
    )
    page.clock.install()
    _open(page, app_server)
    expect(_row(page, RUN_ID)).to_be_visible()

    page.get_by_role("button", name="Load more").click()

    expect(_row(page, THIRD_RUN_ID)).to_be_visible()
    followed = [
        request
        for request in fake_service.requests
        if request.path == "/runs" and request.query.get("before") == cursor
    ]
    assert len(followed) == 2


def test_an_old_answer_does_not_bring_a_deleted_run_back(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService
) -> None:
    runs = [_run(state="completed"), _run(uuid=SECOND_RUN_ID, state="failed")]
    fake_service.answer("GET", "/runs", _page(runs))
    fake_service.answer("DELETE", f"/runs/{RUN_ID}", None, 204)
    page.clock.install()
    _open(page, app_server)
    expect(_row(page)).to_be_visible()
    held: list[Any] = []
    page.route("**/api/v1/runs", lambda route: held.append(route))
    with page.expect_request("**/api/v1/runs"):
        _advance(page)

    page.once("dialog", lambda dialog: dialog.accept())
    _row(page).locator('[data-action="delete"]').click()
    expect(_row(page)).to_have_count(0)
    with page.expect_response("**/api/v1/runs"):
        held[0].continue_()
    page.evaluate("() => new Promise(done => queueMicrotask(done))")
    page.wait_for_timeout(100)
    expect(_row(page)).to_have_count(0)


@pytest.mark.parametrize("moved", [False, True])
def test_the_focus_after_a_slow_deletion(
    page: Page, app_server: SimpleNamespace, fake_service: FakeService, moved: bool
) -> None:
    third = _run(uuid=THIRD_RUN_ID, state="failed")
    others = [_run(uuid=SECOND_RUN_ID, state="failed"), third]
    fake_service.answer("GET", "/runs", _page([others[0], _run(state="completed"), third]))
    fake_service.answer("GET", "/runs", _page(others))
    fake_service.answer("DELETE", f"/runs/{RUN_ID}", None, 204)
    page.clock.install()
    _open(page, app_server)
    held: list[Any] = []
    page.route(f"**/api/v1/runs/{RUN_ID}", lambda route: held.append(route))
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_request(f"**/api/v1/runs/{RUN_ID}"):
        _row(page).locator('[data-action="delete"]').click()
    # The list sees the deletion before its answer arrives.
    with page.expect_response("**/api/v1/runs"):
        _advance(page)
    expect(_row(page)).to_have_count(0)
    chosen = page.locator('nav a[href="/study/edit"]').first
    if moved:
        chosen.focus()

    with page.expect_response(f"**/api/v1/runs/{RUN_ID}"):
        held[0].continue_()
    page.wait_for_timeout(100)
    expect(chosen if moved else _row(page, THIRD_RUN_ID).locator("a")).to_be_focused()
