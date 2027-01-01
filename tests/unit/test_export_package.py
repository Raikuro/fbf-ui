"""Tests for exporting repeatable run packages."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import socket
import threading
import tracemalloc
import zipfile
from collections.abc import Iterator
from typing import Any
from uuid import UUID as UUIDType

import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from support import UUID, Cut, FakeService, definition_answer, run_answer

from fbf.ui import __version__ as ui_version
from fbf.ui.main import create_app
from fbf.ui.orchestration.api_client import (
    ApiClient,
    DefinitionAnswer,
    OutcomeAnswer,
    RunAnswer,
    RunStudyAnswer,
    ServiceError,
)
from fbf.ui.orchestration.export_service import open_package
from fbf.ui.orchestration.study_yaml import study_yaml
from fbf.ui.settings import Settings

# A study as the service gives it: decimals and dates are texts.
_STUDY: dict[str, Any] = {
    "metadata": {"name": "Equity grid", "description": "A grid", "version": "1"},
    "cohorts": {"horizon_years": [30]},
    "allocation_policy": {
        "type": "ConstantAllocationPolicy",
        "equity_allocation": ["0.4", "0.6"],
    },
    "withdrawal_policy": {"type": "ConstantWithdrawalPolicy", "withdrawal_rate": ["0.04"]},
}


def _definition(amount: str = "1000000") -> dict[str, Any]:
    """A definition of the service, which the UI copies and does not interpret."""
    return {
        "config": {"name": "Equity grid"},
        "format_version": 1,
        "initial_wealth": {"amount": amount, "currency": "EUR"},
    }


def test_study_yaml_writes_what_the_service_gives() -> None:
    study = {"a_new_setting": ["0.5", "2000-01-01", "1000"]}

    assert yaml.safe_load(study_yaml(study)) == {"a_new_setting": [0.5, "2000-01-01", 1000]}


def test_study_yaml_keeps_the_texts_that_look_like_numbers() -> None:
    study = {
        "metadata": {"name": "2020", "description": "1.50", "version": "1.1"},
        "dataset": {"historical_data_cutoff": "2016"},
        "allocation_policy": {"configurations": [{"equity_allocation": "0.6"}]},
        "experiments": [{"id": "1", "withdrawal_rate": "0.04", "final_value_target": "0"}],
    }

    assert yaml.safe_load(study_yaml(study)) == study | {
        "experiments": [{"id": "1", "withdrawal_rate": 0.04, "final_value_target": 0}]
    }


@pytest.mark.parametrize(
    "digest",
    ["1" * 64, "12345e678" + "0" * 55],
    ids=["digits", "scientific-notation"],
)
def test_study_yaml_keeps_file_hashes_as_text(digest: str) -> None:
    study = {"dataset": {"files": {"cpi": digest}}}

    assert yaml.safe_load(study_yaml(study)) == study


def test_decimal_precision_is_retained_and_exact_rate_is_numeric() -> None:
    study = {"allocation_policy": {"equity_allocation": ["0.333333333333333333", "0.04"]}}

    output = yaml.safe_load(study_yaml(study))
    rates = output["allocation_policy"]["equity_allocation"]

    assert rates == ["0.333333333333333333", 0.04]
    assert type(rates[1]) is float


def test_api_client_outcome_pages_are_lazy_and_omit_missing_configuration(
    service: FakeService,
) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(0, 0)], "next": "cursor"},
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(1, 1)], "next": None},
    )
    pages = ApiClient(service.url).outcome_pages(UUID)

    assert service.requests == []
    assert next(pages)[0]["cohort_index"] == 0
    assert "configuration_index" not in service.requests[0].query
    assert service.requests[0].query["limit"] == "10000"
    assert next(pages)[0]["cohort_index"] == 1
    assert service.requests[1].query["after"] == "cursor"


def _outcome(
    index: int, cohort: int, **changes: Any
) -> OutcomeAnswer:
    return {
        "configuration_index": index,
        "cohort_index": cohort,
        "cohort_date": f"200{cohort}-01-01",
        "success": cohort % 2 == 0,
        "failure_month": None if cohort % 2 == 0 else 12,
        "failure_state": None if cohort % 2 == 0 else "depleted",
        "final_wealth": str(100000 + cohort),
        "max_drawdown": 0.25,
        "months_simulated": 360,
    } | changes  # type: ignore[return-value]


_SUMMARY_CSV = b"configuration_index,successes\n0,1\n"
_OUTCOMES_CSV = (b"configuration_index,cohort_index\n", b"0,0\n0,1\n")


class PackageClient(ApiClient):
    """A service with one completed run.

    ``repeats_with`` is the capital with which the exported study gives the definition of the run,
    and ``unreadable`` the message of a study that the service cannot read.
    """

    def __init__(
        self,
        amount: str = "1000000",
        repeats_with: str | None = "1000000",
        unreadable: str | None = None,
        outcomes: tuple[bytes, ...] = _OUTCOMES_CSV,
        state: str = "completed",
    ) -> None:
        self.run_answer: RunAnswer = run_answer(state=state)  # type: ignore[assignment]
        self.amount = amount
        self.repeats_with = repeats_with
        self.unreadable = unreadable
        self.outcomes_chunks = outcomes
        self.csv_requests: list[str] = []

    def run(self, uuid: UUIDType | str) -> RunAnswer:
        del uuid
        return self.run_answer

    def definition(self, uuid: UUIDType | str) -> dict[str, Any]:
        del uuid
        return _definition(self.amount)

    def study(self, uuid: UUIDType | str) -> RunStudyAnswer:
        del uuid
        if self.unreadable is not None:
            raise ServiceError(409, "study_unreadable", self.unreadable)
        return {"study": _STUDY, "initial_wealth": self.amount}

    def define(
        self, study: dict[str, Any], initial_wealth: str, *, search_rates: bool = False
    ) -> DefinitionAnswer:
        assert study == yaml.safe_load(study_yaml(_STUDY))
        assert not search_rates
        repeats = initial_wealth == self.repeats_with
        return {
            "definition": "",
            "definition_hash": self.run_answer["definition_hash"] if repeats else "0" * 64,
            "study_name": "Equity grid",
            "configurations": 2,
            "study": study,
        }

    def csv(self, uuid: UUIDType | str, data: str) -> Iterator[bytes]:
        del uuid
        self.csv_requests.append(data)
        yield from (_SUMMARY_CSV,) if data == "summary" else self.outcomes_chunks


_CPI_CONTENT = b"date,cpi\n2020-01-01,1.0"
_CPI_HASH = hashlib.sha256(_CPI_CONTENT).hexdigest()
_STUDY_WITH_FILE = _STUDY | {"dataset": {"files": {"cpi": _CPI_HASH}}}


class FilePackageClient(PackageClient):
    """A completed run with a custom CPI file in its definition."""

    def __init__(self, *, unreadable: str | None = None) -> None:
        super().__init__(unreadable=unreadable)

    def study(self, uuid: UUIDType | str) -> RunStudyAnswer:
        del uuid
        if self.unreadable is not None:
            raise ServiceError(409, "study_unreadable", self.unreadable)
        return {"study": _STUDY_WITH_FILE, "initial_wealth": self.amount}

    def define(
        self, study: dict[str, Any], initial_wealth: str, *, search_rates: bool = False
    ) -> DefinitionAnswer:
        assert study == yaml.safe_load(study_yaml(_STUDY_WITH_FILE))
        assert initial_wealth == self.amount
        assert not search_rates
        return {
            "definition": "",
            "definition_hash": self.run_answer["definition_hash"],
            "study_name": "Equity grid",
            "configurations": 2,
            "study": study,
        }

    def definition(self, uuid: UUIDType | str) -> dict[str, Any]:
        del uuid
        return _definition(self.amount) | {"config": {"data_files": {"cpi": _CPI_HASH}}}

    def file(self, sha256: str) -> bytes:
        assert sha256 == _CPI_HASH
        return _CPI_CONTENT


def _zip(client: PackageClient) -> tuple[bytes, zipfile.ZipFile]:
    content = b"".join(open_package(client, UUID))
    return content, zipfile.ZipFile(io.BytesIO(content))


def test_package_has_expected_order_and_the_csv_of_the_service() -> None:
    _, archive = _zip(PackageClient())

    assert archive.namelist() == [
        "study.yaml",
        "summary.csv",
        "outcomes.csv",
        "manifest.json",
    ]
    assert archive.read("study.yaml").decode() == study_yaml(_STUDY)
    assert archive.read("summary.csv") == _SUMMARY_CSV
    assert archive.read("outcomes.csv") == b"".join(_OUTCOMES_CSV)


def test_manifest_fields_and_file_digests_match_zip_contents() -> None:
    definition = _definition()
    digest = "d" * 64
    _, archive = _zip(PackageClient())
    manifest = json.loads(archive.read("manifest.json"))

    rows = {"summary.csv": 1, "outcomes.csv": 2}
    assert manifest == {
        "format_version": 1,
        "run": {
            "uuid": UUID,
            "study_name": "Test study",
            "created_at": "2026-12-29T10:00:00+00:00",
            "started_at": None,
            "finished_at": None,
        },
        "definition_hash": digest,
        "data_hash": "e" * 64,
        "core_version": "0.1.0.dev0",
        "ui_version": ui_version,
        "initial_wealth": definition["initial_wealth"],
        "study_repeats_run": True,
        "study_note": None,
        "files": {
            name: {
                "sha256": hashlib.sha256(archive.read(name)).hexdigest(),
                "bytes": len(archive.read(name)),
                **({"rows": rows[name]} if name in rows else {}),
            }
            for name in ("study.yaml", "summary.csv", "outcomes.csv")
        },
    }


def test_package_contains_study_data_file_and_reusable_yaml() -> None:
    _, archive = _zip(FilePackageClient())
    manifest = json.loads(archive.read("manifest.json"))
    exported_study = yaml.safe_load(archive.read("study.yaml"))
    data_metadata = manifest["files"]["data/cpi.csv"]

    assert archive.read("data/cpi.csv") == _CPI_CONTENT
    assert exported_study["dataset"]["files"] == {"cpi": "data/cpi.csv"}
    assert data_metadata == {
        "sha256": hashlib.sha256(_CPI_CONTENT).hexdigest(),
        "bytes": len(_CPI_CONTENT),
        "rows": 1,
    }


def test_definition_fallback_also_contains_data_files() -> None:
    _, archive = _zip(FilePackageClient(unreadable="cannot write YAML"))
    manifest = json.loads(archive.read("manifest.json"))

    assert "study.yaml" not in archive.namelist()
    assert json.loads(archive.read("definition.json"))["config"]["data_files"] == {
        "cpi": _CPI_HASH
    }
    assert archive.read("data/cpi.csv") == _CPI_CONTENT
    assert manifest["files"]["data/cpi.csv"]["rows"] == 1


def _serve_run(service: FakeService, run: dict[str, Any]) -> None:
    service.answer("GET", f"/runs/{UUID}", run)
    service.answer("GET", f"/runs/{UUID}/study", {"study": _STUDY, "initial_wealth": "1000000"})
    service.answer("GET", f"/runs/{UUID}/summary.csv", _SUMMARY_CSV)


def test_study_yaml_can_be_parsed_and_submitted_to_repeat_run(
    client: TestClient, service: FakeService
) -> None:
    answer = definition_answer(_STUDY, "the definition", configurations=2)
    _serve_run(
        service,
        run_answer(state="completed", definition_hash=answer["definition_hash"], units=1),
    )
    service.answer("POST", "/definitions", answer)
    service.answer("GET", f"/runs/{UUID}/outcomes.csv", b"".join(_OUTCOMES_CSV))
    package = client.get(f"/api/v1/runs/{UUID}/package")
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        exported_yaml = archive.read("study.yaml").decode()
        assert "definition.json" not in archive.namelist()

    parsed = client.post("/api/v1/study/parse-text", json={"yaml_content": exported_yaml})
    assert parsed.status_code == 200
    service.answer("POST", "/runs", run_answer())
    submitted = client.post("/api/v1/runs", json=parsed.json())

    assert submitted.status_code == 201
    assert service.requests[-1].body == b"the definition"
    sent = [
        json.loads(request.body)["study"]
        for request in service.requests
        if request.path == "/definitions"
    ]
    assert all(study == yaml.safe_load(exported_yaml) for study in sent)


def test_different_initial_capital_includes_definition_json() -> None:
    serialized = json.dumps(_definition("2500000"), sort_keys=True, indent=2).encode()
    _, archive = _zip(PackageClient("2500000", repeats_with="2500000"))
    manifest = json.loads(archive.read("manifest.json"))

    assert manifest["study_repeats_run"] is False
    assert manifest["study_note"] == (
        "The initial capital of this run is 2500000 EUR, "
        "and the UI runs a study with 1000000 EUR. To repeat the run: "
        "fbf run --initial-capital 2500000 study.yaml"
    )
    assert manifest["initial_wealth"] == {"amount": "2500000", "currency": "EUR"}
    assert archive.read("definition.json") == serialized
    assert manifest["files"]["definition.json"]["sha256"] == hashlib.sha256(serialized).hexdigest()


@pytest.mark.parametrize("amount", ["1000000", "2500000"])
def test_a_setting_that_the_yaml_loses_is_said(amount: str) -> None:
    serialized = json.dumps(_definition(amount), sort_keys=True, indent=2).encode()
    _, archive = _zip(PackageClient(amount, repeats_with=None))
    manifest = json.loads(archive.read("manifest.json"))

    assert manifest["study_repeats_run"] is False
    assert manifest["study_note"] == "study.yaml cannot express every setting of this study."
    assert archive.read("definition.json") == serialized


def test_core_unreadable_definition_omits_study_yaml() -> None:
    client = PackageClient(unreadable="the installed fbf-core cannot read INVALID")

    _, archive = _zip(client)
    manifest = json.loads(archive.read("manifest.json"))

    assert archive.namelist() == [
        "definition.json",
        "summary.csv",
        "outcomes.csv",
        "manifest.json",
    ]
    assert manifest["study_repeats_run"] is False
    assert manifest["study_note"] == (
        "This version of the UI cannot write this study as YAML: "
        "the installed fbf-core cannot read INVALID"
    )
    assert manifest["initial_wealth"] == {"amount": "1000000", "currency": "EUR"}


def test_a_study_that_the_service_cannot_read_is_not_a_server_error(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer(
        "GET",
        f"/runs/{UUID}/study",
        {"error": {"code": "study_unreadable", "message": "cannot read it"}},
        409,
    )
    service.answer("GET", f"/runs/{UUID}/definition", _definition())
    service.answer("GET", f"/runs/{UUID}/summary.csv", _SUMMARY_CSV)
    service.answer("GET", f"/runs/{UUID}/outcomes.csv", b"".join(_OUTCOMES_CSV))

    response = client.get(f"/api/v1/runs/{UUID}/package")

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        note = json.loads(archive.read("manifest.json"))["study_note"]
    assert note.endswith("cannot write this study as YAML: cannot read it")


@pytest.mark.parametrize(
    "state", ["queued", "running", "paused", "failed", "cancelled"]
)
def test_incomplete_run_state_is_409_without_other_service_requests(
    state: str, client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state=state))

    response = client.get(f"/api/v1/runs/{UUID}/package")

    assert response.status_code == 409
    assert response.json()["detail"]["error"]["message"] == (
        f"Run {UUID} cannot be exported: it is {state}. Only a completed run can be."
    )
    assert [request.path for request in service.requests] == [f"/runs/{UUID}"]


@pytest.mark.parametrize(
    ("refused_path", "status", "message"),
    [
        (f"/runs/{UUID}", 404, "run not found"),
        (f"/runs/{UUID}/study", 422, "study refused"),
        (f"/runs/{UUID}/definition", 422, "definition refused"),
    ],
)
def test_service_refusal_is_returned_as_http_error_not_zip(
    refused_path: str,
    status: int,
    message: str,
    client: TestClient,
    service: FakeService,
) -> None:
    if refused_path != f"/runs/{UUID}":
        service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    if refused_path.endswith("/definition"):
        service.answer(
            "GET",
            f"/runs/{UUID}/study",
            {"error": {"code": "study_unreadable", "message": "cannot read it"}},
            409,
        )
    service.refuse("GET", refused_path, status, message)

    response = client.get(f"/api/v1/runs/{UUID}/package")

    assert response.status_code == status
    assert response.headers.get("content-type") != "application/zip"
    assert response.json()["detail"]["error"]["message"] == message


def test_the_csv_is_requested_only_as_stream_advances() -> None:
    client = PackageClient()
    stream = open_package(client, UUID)

    assert client.csv_requests == []
    for _chunk in stream:
        if client.csv_requests:
            break
    assert client.csv_requests == ["summary"]


def _memory_peak(chunks: int) -> int:
    class GeneratedClient(PackageClient):
        def csv(self, uuid: UUIDType | str, data: str) -> Iterator[bytes]:
            del uuid
            for number in range(chunks):
                yield "".join(
                    f"0,{number},{row},{row * 7919 % 100003}\n" for row in range(2000)
                ).encode()

    generated = GeneratedClient()
    tracemalloc.start()
    tracemalloc.reset_peak()
    for _chunk in open_package(generated, UUID):
        pass
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def test_stream_memory_does_not_scale_with_the_size_of_the_csv() -> None:
    ten_chunk_peak = _memory_peak(10)
    forty_chunk_peak = _memory_peak(40)

    assert forty_chunk_peak < ten_chunk_peak * 1.5


def test_an_error_halfway_through_the_csv_never_finishes_the_zip() -> None:
    class FailingClient(PackageClient):
        def csv(self, uuid: UUIDType | str, data: str) -> Iterator[bytes]:
            yield from super().csv(uuid, data)
            if data == "outcomes":
                raise RuntimeError("the rest is unavailable")

    stream = open_package(FailingClient(), UUID)
    partial: list[bytes] = []

    with pytest.raises(RuntimeError, match="the rest"):
        for chunk in stream:
            partial.append(chunk)

    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO(b"".join(partial)))


def test_a_csv_is_asked_again_while_the_service_is_busy(
    service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []
    monkeypatch.setattr("fbf.ui.orchestration.api_client.time.sleep", waits.append)
    service.headers["Retry-After"] = "5"
    path = f"/runs/{UUID}/outcomes.csv"
    service.refuse("GET", path, 503, "too many exports are running")
    service.answer("GET", path, b"a\n1\n")

    assert b"".join(ApiClient(service.url).csv(UUID, "outcomes")) == b"a\n1\n"
    assert waits == [5]


@pytest.mark.parametrize("answer", [Cut(b"a\n"), {"not": "a CSV"}])
def test_a_csv_that_is_not_whole_or_not_a_csv_is_an_error(
    service: FakeService, answer: object
) -> None:
    path = f"/runs/{UUID}/summary.csv"
    # A 201 has no content type of CSV in the fake service.
    service.answer("GET", path, answer, 200 if isinstance(answer, Cut) else 201)

    with pytest.raises(ServiceError):
        list(ApiClient(service.url).csv(UUID, "summary"))


def test_browser_sees_that_a_download_was_cut(service: FakeService) -> None:
    """Over a real server, because the test client raises the error of the application."""
    _serve_run(service, run_answer(state="completed"))
    service.answer("POST", "/definitions", definition_answer(_STUDY, "the definition"))
    service.answer("GET", f"/runs/{UUID}/definition", _definition())
    service.answer("GET", f"/runs/{UUID}/outcomes.csv", Cut(_OUTCOMES_CSV[0]))
    server = uvicorn.Server(
        uvicorn.Config(create_app(Settings(service.url)), port=0, log_level="critical")
    )
    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", listener.getsockname()[1], timeout=30)
        try:
            connection.request("GET", f"/api/v1/runs/{UUID}/package")
            response = connection.getresponse()
            assert response.status == 200
            with pytest.raises(http.client.IncompleteRead):
                response.read()
        finally:
            connection.close()
            server.should_exit = True
            thread.join(timeout=10)
