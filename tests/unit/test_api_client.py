"""Tests for the fbf-api HTTP client."""

from __future__ import annotations

import socket
import threading

import pytest
from support import UUID, FakeService

from fbf.ui.errors import RequestError
from fbf.ui.orchestration.api_client import ApiClient


def test_envelope_keeps_status_code_and_message(service: FakeService) -> None:
    service.refuse("GET", f"/runs/{UUID}", 409, "already finished")
    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).run(UUID)
    assert caught.value.status == 409
    assert caught.value.code == "some_code"
    assert caught.value.message == "already finished"


def test_connection_refused_has_503_and_start_instructions() -> None:
    client = ApiClient("http://127.0.0.1:1")
    with pytest.raises(RequestError) as caught:
        client.run(UUID)
    assert caught.value.status == 503
    assert caught.value.code == "service_unavailable"
    assert "127.0.0.1:1" in caught.value.message
    assert "fbf-api serve" in caught.value.message


def test_html_answer_is_not_the_service(service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}", b"<html>200</html>", 200)
    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).run(UUID)
    assert caught.value.status == 502
    assert caught.value.code == "not_the_service"

    service.answer("GET", f"/runs/{UUID}", b"<html>500</html>", 500)
    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).run(UUID)
    assert caught.value.status == 502
    assert caught.value.code == "not_the_service"


def test_environment_proxy_is_ignored(
    monkeypatch: pytest.MonkeyPatch, service: FakeService
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    service.answer("GET", f"/runs/{UUID}", {"uuid": UUID})
    answer = ApiClient(service.url).run(UUID)
    assert answer["uuid"] == UUID


def test_outcomes_follows_pages_and_sends_after(service: FakeService) -> None:
    def outcome(index: int) -> dict[str, object]:
        return {
            "configuration_index": 2,
            "cohort_index": index,
            "cohort_date": f"200{index}-01-01",
            "success": True,
            "failure_month": None,
            "failure_state": None,
            "final_wealth": "100",
            "max_drawdown": None,
            "months_simulated": 12,
        }

    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [outcome(0)], "next": "cursor-1"},
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [outcome(1)], "next": None},
    )
    outcomes = ApiClient(service.url).outcomes(UUID, 2)
    assert [item["cohort_index"] for item in outcomes] == [0, 1]
    assert service.requests[0].query["configuration_index"] == "2"
    assert "after" not in service.requests[0].query
    assert service.requests[1].query["configuration_index"] == "2"
    assert service.requests[1].query["after"] == "cursor-1"


def test_busy_503_is_not_retried(service: FakeService) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}",
        {"error": {"code": "busy", "message": "try later"}},
        503,
    )
    with pytest.raises(RequestError):
        ApiClient(service.url).run(UUID)
    assert len(service.requests) == 1


def test_definition_is_sent_byte_for_byte(service: FakeService) -> None:
    text = "metadata:\n  name: exact\nwithdrawal_rate: 0.0400\n"
    service.answer("POST", "/runs", {"uuid": UUID})
    ApiClient(service.url).create_run(text)
    assert service.requests[0].body == text.encode("utf-8")


def test_closed_connection_after_post_says_run_may_exist() -> None:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]

    def close_connection() -> None:
        connection, _ = listener.accept()
        connection.close()
        listener.close()

    thread = threading.Thread(target=close_connection)
    thread.start()
    with pytest.raises(RequestError) as caught:
        ApiClient(f"http://127.0.0.1:{port}").create_run("metadata: {}")
    thread.join(timeout=5)
    assert caught.value.status == 503
    assert "The run may exist" in caught.value.message
