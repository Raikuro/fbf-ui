"""Tests for the fbf-api HTTP client."""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable
from urllib.error import URLError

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


def test_delete_accepts_an_empty_204(service: FakeService) -> None:
    service.answer("DELETE", f"/runs/{UUID}", None, 204)
    ApiClient(service.url).delete(UUID)
    assert [(request.method, request.path) for request in service.requests] == [
        ("DELETE", f"/runs/{UUID}")
    ]


def test_empty_200_is_still_not_the_service(service: FakeService) -> None:
    service.answer("DELETE", f"/runs/{UUID}", b"", 200)
    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).delete(UUID)
    assert caught.value.status == 502
    assert caught.value.code == "not_the_service"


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


def test_study_files_are_uploaded_as_csv_and_downloaded(service: FakeService) -> None:
    content = b"date,value\n2020,1"
    client = ApiClient(service.url)

    digest = client.send_file(content)

    assert len(digest) == 64
    assert service.requests[0].path == "/files"
    assert service.requests[0].headers["Content-Type"] == "text/csv"
    assert service.requests[0].body == content
    assert client.file(digest) == content
    assert service.requests[1].path == f"/files/{digest}"


def test_study_file_download_keeps_service_error(service: FakeService) -> None:
    service.refuse("GET", f"/files/{'0' * 64}", 404, "file not found")

    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).file("0" * 64)

    assert (caught.value.status, caught.value.code, caught.value.message) == (
        404,
        "some_code",
        "file not found",
    )


def test_study_file_upload_keeps_service_error(service: FakeService) -> None:
    service.refuse("POST", "/files", 413, "file is too large")

    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).send_file(b"data")

    assert (caught.value.status, caught.value.code, caught.value.message) == (
        413,
        "some_code",
        "file is too large",
    )


@pytest.mark.parametrize(
    ("request_it", "expected"),
    [
        (lambda client: client.create_run("metadata: {}"), "The run may exist"),
        (lambda client: client.delete(UUID), "The run may have been deleted"),
    ],
)
def test_closed_connection_after_a_change_says_that_it_may_have_worked(
    request_it: Callable[[ApiClient], object], expected: str
) -> None:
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
        request_it(ApiClient(f"http://127.0.0.1:{port}"))
    thread.join(timeout=5)
    assert caught.value.status == 503
    assert expected in caught.value.message


@pytest.mark.parametrize("failure", [BrokenPipeError("pipe"), ConnectionResetError("reset")])
def test_failure_while_sending_a_study_says_run_may_exist(
    monkeypatch: pytest.MonkeyPatch, failure: OSError
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise URLError(failure)

    client = ApiClient("http://127.0.0.1:1")
    monkeypatch.setattr(client._opener, "open", fail)
    with pytest.raises(RequestError) as caught:
        client.create_run("metadata: {}")
    assert "The run may exist" in caught.value.message


def test_refused_connection_does_not_say_run_may_exist() -> None:
    with pytest.raises(RequestError) as caught:
        ApiClient("http://127.0.0.1:1").create_run("metadata: {}")
    assert "The run may exist" not in caught.value.message


def test_outcomes_of_an_unfinished_run_are_refused(service: FakeService) -> None:
    service.answer(
        "GET", f"/runs/{UUID}/outcomes", {"complete": False, "outcomes": [], "next": None}
    )
    with pytest.raises(RequestError) as caught:
        ApiClient(service.url).outcomes(UUID, 0)
    assert (caught.value.status, caught.value.code) == (409, "RESULT_NOT_READY")


def test_trajectory_asks_for_one_cohort_of_one_configuration(service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/trajectories", {"cohorts": [{"cohort_index": 7}]})
    assert ApiClient(service.url).trajectory(UUID, 3, 7)["cohort_index"] == 7
    assert service.requests[0].query == {
        "configuration_index": "3",
        "first_cohort": "7",
        "cohorts": "1",
    }
