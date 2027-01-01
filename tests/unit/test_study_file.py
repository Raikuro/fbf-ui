"""The YAML of a study as the JSON that the service reads, and what happens without it."""

from __future__ import annotations

import hashlib
import json
import tracemalloc
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.orchestration.api_client import ApiClient
from fbf.ui.orchestration.study_file import send_files
from fbf.ui.settings import Settings

_STUDY = """\
metadata: {name: Dates, version: 1.0}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6, '0.7']}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30], start_date: 1960-01-01, end_date: '1970-12'}
"""
_FORM: dict[str, Any] = {
    "allocation_policy_type": "ConstantAllocationPolicy",
    "allocation_policy_values": [0.6],
    "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
    "withdrawal_policy_values": [0.04],
    "horizon_years": [30],
}


def _bomb(first: str) -> str:
    lines = [f"a0: &a0 {first}"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 10)]
    return "\n".join(lines) + "\n"


def _merge_bomb() -> str:
    lines = ["a0: &a0 {k: 1, l: 2}"]
    lines += [f"a{i}: &a{i}\n  <<: [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 10)]
    return "\n".join(lines) + "\n"


def _parse(client: TestClient, text: str) -> Any:
    return client.post("/api/v1/study/parse-text", json={"yaml_content": text})


def test_dates_are_sent_as_iso_texts(client: TestClient, service: FakeService) -> None:
    service.read_studies()

    assert _parse(client, _STUDY).status_code == 200

    (request,) = service.requests
    sent = json.loads(request.body)
    assert sent["study"]["cohorts"] == {
        "horizon_years": [30],
        "start_date": "1960-01-01",
        "end_date": "1970-12",
    }
    assert sent["study"]["allocation_policy"]["equity_allocation"] == [0.6, "0.7"]
    assert sent["study"]["metadata"]["version"] == 1.0
    assert (sent["initial_wealth"], sent["search_rates"]) == ("1000000", False)


def test_send_files_uploads_duplicate_paths_once_and_keeps_input_unchanged(
    service: FakeService,
) -> None:
    original = {
        "dataset": {
            "files": {
                "cpi": "data.csv",
                "equity": "data.csv",
                "bonds": "b" * 64,
                "cape": None,
            }
        }
    }
    content = b"date,value\n2020-01-01,1"

    result = send_files(ApiClient(service.url), original, lambda path: content)

    digest = hashlib.sha256(content).hexdigest()
    assert result == {
        "dataset": {
            "files": {"cpi": digest, "equity": digest, "bonds": "b" * 64, "cape": None}
        }
    }
    assert original["dataset"]["files"] == {
        "cpi": "data.csv",
        "equity": "data.csv",
        "bonds": "b" * 64,
        "cape": None,
    }
    assert [request.path for request in service.requests] == ["/files"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("cohorts: {start_date: 1960-01-01 10:00:00}", "cohorts.start_date must be a date"),
        ("metadata: {name: !!set {a: null}}", "metadata.name is a set, which JSON cannot hold"),
        ("metadata: {name: !!binary aGk=}", "metadata.name is binary data"),
        ("metadata: {1: a}", "metadata has a key that is not text: 1"),
        ("experiments: [{id: 2020-01-01}]", "experiments[0].id must be a text, not a date"),
        ("dataset: {identifier: 2020-01-01}", "dataset.identifier must be a text"),
        ("expense_ratio: .nan", "expense_ratio must be a finite number"),
        ("cohorts: {horizon_years: [30, .inf]}", "cohorts.horizon_years[1] must be a finite"),
        ("a: &a [*a]", "nested too deeply"),
        ("a: " + "[" * 5000 + "]" * 5000, "recursion"),
        ("metadata: {name: " + "x" * 1_100_000 + "}", "the study is too large"),
        (_bomb("[x, x, x, x, x, x, x, x, x, x]"), "the study is too large"),
        (_bomb("[[], [], [], [], [], [], [], [], [], []]"), "the study is too large"),
        (_bomb("{" + "k" * 1000 + ": []}"), "the study is too large"),
    ],
    ids=[
        "datetime", "set", "binary", "key", "date-id", "date-identifier", "nan", "inf",
        "self", "deep", "long", "bomb", "empty-bomb", "key-bomb",
    ],
)
def test_what_json_cannot_hold_is_refused_and_not_sent(
    client: TestClient, service: FakeService, text: str, message: str
) -> None:
    tracemalloc.start()
    try:
        response = _parse(client, text)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert response.status_code == 400
    assert message in response.json()["detail"]["error"]["message"]
    assert service.requests == []
    assert peak < 200 * 2**20


def test_merge_keys_that_repeat_aliases_do_not_take_memory(
    client: TestClient, service: FakeService
) -> None:
    # PyYAML before 6.0.4 repeats the merged keys, which is refused here. Later ones drop them,
    # and then the service refuses the unknown settings.
    service.refuse("POST", "/definitions", 400, "unknown settings")
    tracemalloc.start()
    try:
        response = _parse(client, _merge_bomb())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert response.status_code == 400
    assert peak < 200 * 2**20


@pytest.mark.parametrize("status", [400, 413, 422])
def test_a_refusal_of_the_service_is_a_refused_study(
    client: TestClient, service: FakeService, status: int
) -> None:
    service.refuse("POST", "/definitions", status, "dataset must be a mapping")

    response = _parse(client, _STUDY)

    assert response.status_code == 400
    assert response.json()["detail"]["error"] == {
        "code": "INVALID_SCHEMA",
        "message": "dataset must be a mapping",
    }


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (FileNotFoundError, "dataset.files.cpi: file not found: data/cpi.csv"),
        (IsADirectoryError, "dataset.files.cpi: is a directory: data/cpi.csv"),
        (PermissionError, "dataset.files.cpi: file is unreadable: data/cpi.csv"),
    ],
)
def test_send_files_reports_local_read_errors(
    service: FakeService, error: type[OSError], message: str
) -> None:
    study = {"dataset": {"files": {"cpi": "data/cpi.csv"}}}

    def unreadable(path: str) -> bytes:
        raise error(path)

    with pytest.raises(ValueError, match=message.replace(".", r"\.")) as caught:
        send_files(ApiClient(service.url), study, unreadable)

    assert str(caught.value) == message
    assert service.requests == []


@pytest.mark.parametrize("status", [400, 413, 422])
def test_send_files_names_setting_and_path_when_service_refuses(
    service: FakeService, status: int
) -> None:
    service.refuse("POST", "/files", status, "invalid CSV")

    with pytest.raises(
        ValueError, match=r"dataset\.files\.cpi: data/cpi\.csv: invalid CSV"
    ):
        send_files(
            ApiClient(service.url),
            {"dataset": {"files": {"cpi": "data/cpi.csv"}}},
            lambda _: b"not,csv",
        )

    assert [request.path for request in service.requests] == ["/files"]


def test_parse_text_forbidden_file_path_is_403_without_absolute_path(
    client: TestClient,
    service: FakeService,
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service.read_studies()
    monkeypatch.setattr("fbf.ui.api.study._service._workspace_root", tmp_path.resolve())
    response = _parse(
        client,
        _STUDY + "dataset:\n  files:\n    cpi: ../outside/cpi.csv\n",
    )

    assert response.status_code == 403
    message = response.json()["detail"]["error"]["message"]
    assert "outside permitted workspace root" in message
    assert str(tmp_path.parent) not in message
    assert service.requests == []


def test_non_text_file_value_is_sent_unchanged_for_service_validation(
    client: TestClient, service: FakeService
) -> None:
    service.refuse("POST", "/definitions", 400, "dataset.files.cpi must be text")
    response = _parse(
        client,
        _STUDY + "dataset:\n  files:\n    cpi: 123\n",
    )

    assert response.status_code == 400
    sent = json.loads(service.requests[0].body)["study"]
    assert sent["dataset"]["files"]["cpi"] == 123
    assert [request.path for request in service.requests] == ["/definitions"]


def test_parse_path_forbidden_is_403_without_absolute_path(
    client: TestClient,
    service: FakeService,
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("fbf.ui.api.study._service._workspace_root", tmp_path.resolve())
    response = client.post("/api/v1/study/parse-path", json={"path": "../outside.yaml"})

    assert response.status_code == 403
    message = response.json()["detail"]["error"]["message"]
    assert "outside permitted workspace root" in message
    assert str(tmp_path.parent) not in message
    assert service.requests == []


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/study/parse-text", {"yaml_content": _STUDY}),
        ("/api/v1/study/parse-path", {"path": "study.yaml"}),
        ("/api/v1/study/validate-form", _FORM),
        ("/api/v1/study/validate-form", _FORM | {"source_yaml": _STUDY}),
        ("/api/v1/study/export", _FORM),
        ("/api/v1/study/preview", _FORM),
        ("/api/v1/runs", _FORM),
        ("/api/v1/optimize", {"equity_allocation": "0.5", "horizon_years": 30}),
    ],
)
def test_a_stopped_service_is_said_when_a_study_is_read(
    path: str, body: dict[str, Any], tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "study.yaml").write_text(_STUDY, encoding="utf-8")
    monkeypatch.setattr("fbf.ui.api.study._service._workspace_root", tmp_path.resolve())
    app = create_app(Settings("http://127.0.0.1:1"))
    with TestClient(app, base_url="http://localhost") as stopped:
        assert stopped.get("/study/edit").status_code == 200
        response = stopped.post(path, json=body)

    assert response.status_code == 503
    error = response.json()["detail"]["error"]
    assert error["code"] == "service_unavailable"
    assert "fbf-api does not answer" in error["message"]
