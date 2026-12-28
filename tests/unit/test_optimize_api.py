"""Unit tests for the SWR optimization HTTP API."""

from __future__ import annotations

import threading
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from fbf.core import CoreError

from fbf.ui.api import errors as api_errors, optimize as optimize_api
from fbf.ui.main import create_app
from fbf.ui.orchestration import optimization_service as opt
from fbf.ui.orchestration.execution_service import ExecutionStatus
from fbf.ui.orchestration.optimization_service import (
    OptimizationService,
    SwrCriterion,
    SwrCurveRequest,
    _SimulationOutcome,
)
from fbf.ui.orchestration.study_service import StudyService


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "equity_allocation": 1.0,
        "horizon_years": 30,
        "data_dir": ".",
        "rate_min": 0.03,
        "rate_max": 0.04,
        "rate_step": 0.01,
        "target_success_rate": 0.5,
        "precision": 0.001,
    }
    payload.update(overrides)
    return payload


def _fake_simulation(
    request: SwrCurveRequest,
    data_dir: str,
    criterion: SwrCriterion,
    rate: Decimal,
) -> _SimulationOutcome:
    if criterion is SwrCriterion.DEPLETION:
        success_count = 8 if rate <= Decimal("0.04") else 2
    else:
        success_count = 6 if rate <= Decimal("0.03") else 1
    return _SimulationOutcome(
        success_count=success_count,
        total_cohorts=10,
        terminal_wealth=tuple(Decimal(index * 1000) for index in range(10)),
    )


@pytest.fixture(autouse=True)
def _fast_core(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        opt,
        "build_study_plan",
        lambda *args, **kwargs: SimpleNamespace(
            plan=SimpleNamespace(units=(object(),))
        ),
    )
    monkeypatch.setattr(opt, "_run_simulation", _fake_simulation)


@pytest.fixture
def service() -> Generator[OptimizationService]:
    svc = OptimizationService(max_workers=1)
    yield svc
    svc.shutdown(wait=True)


@pytest.fixture
def client(service: OptimizationService) -> Generator[TestClient]:
    with (
        patch("fbf.ui.api.optimize._service", service),
        patch("fbf.ui.main._optimization_service", service),
    ):
        app = create_app()
        with TestClient(app) as test_client:
            yield test_client


def _wait_completed(service: OptimizationService, job_id: str) -> None:
    final = service._wait_for_terminal(job_id, timeout=2.0)
    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED, final.error_message


def test_post_optimize_creates_job_and_state(
    client: TestClient, service: OptimizationService
) -> None:
    response = client.post("/api/v1/optimize", json=_payload())

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "QUEUED"
    assert data["phase"] == "queued"
    assert data["job_id"]

    job_id = data["job_id"]
    _wait_completed(service, job_id)
    state_response = client.get(f"/api/v1/optimize/{job_id}")
    assert state_response.status_code == 200
    assert state_response.json()["job_id"] == job_id
    assert state_response.json()["status"] == "COMPLETED"
    assert state_response.json()["phase"] == "done"


def test_post_optimize_invalid_fields_returns_422(client: TestClient) -> None:
    response = client.post("/api/v1/optimize", json=_payload(rate_min=0.0))
    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        '{"equity_allocation":NaN,"horizon_years":30,"data_dir":"."}',
        '{"equity_allocation":1,"horizon_years":30,"rate_min":Infinity,"data_dir":"."}',
        '{"equity_allocation":1,"horizon_years":1e400,"data_dir":"."}',
    ],
)
def test_non_finite_json_numbers_return_serializable_validation_errors(
    client: TestClient, body: str
) -> None:
    response = client.post(
        "/api/v1/optimize", content=body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list)
    assert {"type", "loc", "msg", "input"} <= set(detail[0])
    assert isinstance(detail[0]["input"], str)


def test_post_optimize_decimal_constraints_return_422(client: TestClient) -> None:
    for override in (
        {"rate_step": 0.00001},
        {"precision": 0.0010001},
        {"initial_wealth": 1.234},
        {"equity_allocation": "1e-999999999"},
    ):
        response = client.post("/api/v1/optimize", json=_payload(**override))
        assert response.status_code == 422, override


def test_get_optimize_not_found(client: TestClient) -> None:
    response = client.get("/api/v1/optimize/missing")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "JOB_NOT_FOUND"


def test_post_optimize_data_dir_errors(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing_param = _payload()
    missing_param.pop("data_dir")
    response = client.post("/api/v1/optimize", json=missing_param)
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_REQUIRED"

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    data_file = workspace / "dataset.csv"
    data_file.write_text("a,b\n", encoding="utf-8")
    monkeypatch.setattr(
        api_errors,
        "_study_service",
        StudyService(workspace_root=workspace),
    )
    monkeypatch.setattr(optimize_api, "_study_service", api_errors._study_service)

    not_found = client.post("/api/v1/optimize", json=_payload(data_dir="missing"))
    assert not_found.status_code == 404
    assert not_found.json()["detail"]["error"]["code"] == "DATA_DIR_NOT_FOUND"

    not_dir = client.post(
        "/api/v1/optimize", json=_payload(data_dir="dataset.csv")
    )
    assert not_dir.status_code == 400
    assert not_dir.json()["detail"]["error"]["code"] == "DATA_DIR_NOT_DIRECTORY"

    relative_escape = client.post(
        "/api/v1/optimize", json=_payload(data_dir="../..")
    )
    assert relative_escape.status_code == 403
    assert relative_escape.json()["detail"]["error"]["code"] == "DATA_DIR_FORBIDDEN"

    absolute_escape = client.post(
        "/api/v1/optimize", json=_payload(data_dir=str(outside))
    )
    assert absolute_escape.status_code == 403
    assert absolute_escape.json()["detail"]["error"]["code"] == (
        "DATA_DIR_FORBIDDEN"
    )


def test_post_optimize_overlong_data_dir_is_a_client_error(
    client: TestClient,
) -> None:
    """Python versions differ: a long name is either missing or an OSError."""
    response = client.post("/api/v1/optimize", json=_payload(data_dir="x" * 300))
    assert response.status_code in (400, 404)
    assert "/" not in response.json()["detail"]["error"]["message"]


def test_post_optimize_invalid_data_dir_is_generic_400(client: TestClient) -> None:
    response = client.post(
        "/api/v1/optimize", json=_payload(data_dir="bad\x00path")
    )
    assert response.status_code == 400
    error = response.json()["detail"]["error"]
    assert error["code"] == "DATA_DIR_INVALID"
    assert "/" not in error["message"]


def test_post_optimize_data_dir_resolution_oserror_does_not_leak_path(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: str | None) -> Path:
        raise OSError("private /server/absolute/location")

    monkeypatch.setattr(
        optimize_api,
        "_study_service",
        SimpleNamespace(resolve_data_dir=fail),
    )
    response = client.post("/api/v1/optimize", json=_payload())
    assert response.status_code == 400
    error = response.json()["detail"]["error"]
    assert error["code"] == "DATA_DIR_INVALID"
    assert "/server/absolute/location" not in error["message"]


@pytest.mark.parametrize(
    "error",
    [
        ValueError("secret /private/path missing dataset"),
        OSError("secret /private/path missing file"),
        CoreError("secret /private/path core failure"),
    ],
)
def test_post_optimize_invalid_study_is_generic(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    def failing_build(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(opt, "build_study_plan", failing_build)
    response = client.post("/api/v1/optimize", json=_payload())
    assert response.status_code == 400
    detail = response.json()["detail"]["error"]
    assert detail["code"] == "INVALID_STUDY"
    assert "private" not in detail["message"]
    assert "secret" not in detail["message"]


def test_post_optimize_unexpected_study_error_is_logged(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def failing_build(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("unexpected /private/path boom")

    monkeypatch.setattr(opt, "build_study_plan", failing_build)
    caplog.set_level("ERROR")
    response = client.post("/api/v1/optimize", json=_payload())
    assert response.status_code == 400
    detail = response.json()["detail"]["error"]
    assert detail["code"] == "INVALID_STUDY"
    assert "private" not in detail["message"]
    assert "Unexpected error building" in caplog.text


def test_result_not_ready_and_result_success(
    client: TestClient,
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        started.set()
        assert release.wait(timeout=5.0)
        return _fake_simulation(request, data_dir, criterion, rate)

    monkeypatch.setattr(opt, "_run_simulation", blocking_fake)
    response = client.post("/api/v1/optimize", json=_payload())
    assert response.status_code == 201
    job_id = response.json()["job_id"]
    assert started.wait(timeout=2.0)

    not_ready = client.get(f"/api/v1/optimize/{job_id}/result")
    assert not_ready.status_code == 409
    assert not_ready.json()["detail"]["error"]["code"] == "RESULT_NOT_READY"

    not_ready_dist = client.get(
        f"/api/v1/optimize/{job_id}/distribution",
        params={"withdrawal_rate": 0.03},
    )
    assert not_ready_dist.status_code == 409
    assert not_ready_dist.json()["detail"]["error"]["code"] == "RESULT_NOT_READY"

    release.set()
    _wait_completed(service, job_id)

    result_response = client.get(f"/api/v1/optimize/{job_id}/result")
    assert result_response.status_code == 200
    body = result_response.json()
    assert body["result"]["job_id"] == job_id
    assert [point["withdrawal_rate"] for point in body["result"]["points"]] == [
        0.03,
        0.04,
    ]
    assert body["chart"]["chart_type"] == "line"
    assert body["chart"]["x_axis_label"] == "Withdrawal Rate (%)"
    assert body["result"]["solutions"] == [
        {
            "criterion": "depletion",
            "status": "at_range_maximum",
            "withdrawal_rate": 0.04,
            "success_rate": 0.8,
        },
        {
            "criterion": "preservation",
            "status": "found",
            "withdrawal_rate": 0.03,
            "success_rate": 0.6,
        },
    ]
    assert [dataset["label"] for dataset in body["chart"]["datasets"]][:2] == [
        "Capital not depleted",
        "Capital preserved",
    ]


def test_result_not_found(client: TestClient) -> None:
    response = client.get("/api/v1/optimize/missing/result")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "JOB_NOT_FOUND"


@pytest.mark.parametrize("terminal", [ExecutionStatus.FAILED, ExecutionStatus.CANCELLED])
def test_result_endpoints_reject_failed_and_cancelled_jobs(
    client: TestClient,
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
    terminal: ExecutionStatus,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocked(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        started.set()
        assert release.wait(timeout=3.0)
        return _fake_simulation(request, data_dir, criterion, rate)

    monkeypatch.setattr(opt, "_run_simulation", blocked)
    response = client.post("/api/v1/optimize", json=_payload())
    job_id = response.json()["job_id"]
    assert started.wait(timeout=2.0)
    if terminal == ExecutionStatus.FAILED:
        service._finish_failed(job_id)
    else:
        service._finish_cancelled(job_id)
    release.set()
    final = service._wait_for_terminal(job_id, timeout=2.0)
    assert final is not None and final.status == terminal

    for endpoint in ("result", "distribution"):
        kwargs = {"params": {"withdrawal_rate": 0.03}} if endpoint == "distribution" else {}
        rejected = client.get(f"/api/v1/optimize/{job_id}/{endpoint}", **kwargs)
        assert rejected.status_code == 409
        assert rejected.json()["detail"]["error"]["code"] == "RESULT_NOT_READY"


def test_distribution_success_matches_core_verdicts(
    client: TestClient, service: OptimizationService
) -> None:
    response = client.post(
        "/api/v1/optimize",
        json=_payload(
            rate_min=0.0305,
            rate_max=0.0615,
            rate_step=0.01,
        ),
    )
    assert response.status_code == 201
    job_id = response.json()["job_id"]
    _wait_completed(service, job_id)
    result = client.get(f"/api/v1/optimize/{job_id}/result").json()["result"]

    # The fake succeeds up to 4%, so the solver must land within 0.1 points below.
    maximum_rate = result["solutions"][0].pop("withdrawal_rate")
    assert 0.039 <= maximum_rate <= 0.04
    assert result["solutions"] == [
        {
            "criterion": "depletion",
            "status": "found",
            "success_rate": 0.8,
        },
        {
            "criterion": "preservation",
            "status": "none",
            "withdrawal_rate": None,
            "success_rate": None,
        },
    ]
    for point in result["points"]:
        distribution = client.get(
            f"/api/v1/optimize/{job_id}/distribution",
            params={"withdrawal_rate": point["withdrawal_rate"]},
        )
        assert distribution.status_code == 200, point
        body = distribution.json()
        assert body["withdrawal_rate"] == point["withdrawal_rate"]
        assert body["total_cohorts"] == point["total_cohorts"]
        expected = (0.2, 0.1) if point["withdrawal_rate"] == 0.0305 else (0.8, 0.1)
        assert body["depletion_probability"] == pytest.approx(expected[0])
        assert body["preservation_probability"] == expected[1]
        assert body["percentiles"] == pytest.approx(
            {"p10": 900.0, "p50": 4500.0, "p90": 8100.0}
        )
        assert body["chart"]["chart_type"] == "bar"
        assert body["chart"]["x_axis_label"] == "Terminal Wealth (real EUR)"
        assert body["chart"]["y_axis_label"] == "Cohorts"
        assert [item["count"] for item in body["chart"]["datasets"][0]["data"]] == [
            1, 0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0, 1
        ]


def test_distribution_errors(
    client: TestClient, service: OptimizationService
) -> None:
    missing = client.get(
        "/api/v1/optimize/missing/distribution",
        params={"withdrawal_rate": 0.03},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["error"]["code"] == "JOB_NOT_FOUND"

    response = client.post("/api/v1/optimize", json=_payload())
    assert response.status_code == 201
    job_id = response.json()["job_id"]
    _wait_completed(service, job_id)

    not_in_grid = client.get(
        f"/api/v1/optimize/{job_id}/distribution",
        params={"withdrawal_rate": 0.035},
    )
    assert not_in_grid.status_code == 400
    assert not_in_grid.json()["detail"]["error"]["code"] == "RATE_NOT_IN_GRID"

    for raw in ("nan", "infinity", "garbage"):
        invalid = client.get(
            f"/api/v1/optimize/{job_id}/distribution",
            params={"withdrawal_rate": raw},
        )
        assert invalid.status_code == 422, raw


def test_cancel_running_job_and_terminal_conflict(
    client: TestClient,
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        started.set()
        assert release.wait(timeout=5.0)
        return _fake_simulation(request, data_dir, criterion, rate)

    monkeypatch.setattr(opt, "_run_simulation", blocking_fake)
    try:
        response = client.post("/api/v1/optimize", json=_payload())
        assert response.status_code == 201
        job_id = response.json()["job_id"]
        assert started.wait(timeout=2.0)

        cancel_response = client.post(f"/api/v1/optimize/{job_id}/cancel")
        assert cancel_response.status_code == 200
        assert cancel_response.json()["status"] == "CANCELLING"

        release.set()
        final = service._wait_for_terminal(job_id, timeout=2.0)
        assert final is not None
        assert final.status == ExecutionStatus.CANCELLED

        already_terminal = client.post(f"/api/v1/optimize/{job_id}/cancel")
        assert already_terminal.status_code == 409
        assert already_terminal.json()["detail"]["error"]["code"] == "INVALID_STATE"

        result = client.get(f"/api/v1/optimize/{job_id}/result")
        assert result.status_code == 409
        assert result.json()["detail"]["error"]["code"] == "RESULT_NOT_READY"
    finally:
        release.set()


def test_cancel_queued_job(
    client: TestClient,
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        started.set()
        assert release.wait(timeout=5.0)
        return _fake_simulation(request, data_dir, criterion, rate)

    monkeypatch.setattr(opt, "_run_simulation", blocking_fake)
    try:
        first = client.post("/api/v1/optimize", json=_payload())
        assert first.status_code == 201
        assert started.wait(timeout=2.0)
        second = client.post("/api/v1/optimize", json=_payload())
        assert second.status_code == 201
        second_id = second.json()["job_id"]
        assert client.get(f"/api/v1/optimize/{second_id}").json()["status"] == "QUEUED"

        cancelled = client.post(f"/api/v1/optimize/{second_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"
        assert client.get(f"/api/v1/optimize/{second_id}").json()["status"] == (
            "CANCELLED"
        )
    finally:
        release.set()
        first_id = first.json()["job_id"]
        service._wait_for_terminal(first_id, timeout=2.0)


def test_cancel_not_found(client: TestClient) -> None:
    response = client.post("/api/v1/optimize/missing/cancel")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "JOB_NOT_FOUND"


def test_lifespan_shuts_down_optimization_service() -> None:
    mock_service = MagicMock()
    with (
        patch("fbf.ui.main._optimization_service", mock_service),
        patch("fbf.ui.main._execution_service", MagicMock()),
        TestClient(create_app()),
    ):
        pass
    mock_service.shutdown.assert_called_once_with(wait=False)
