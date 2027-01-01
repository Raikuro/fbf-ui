"""Tests for study plan preview API endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from support import FakeService

PAYLOAD = {
    "name": "Test Study",
    "description": "A test study",
    "version": "1.0",
    "allocation_policy_type": "ConstantAllocationPolicy",
    "allocation_policy_values": [0.6, 0.7],
    "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
    "withdrawal_policy_values": [0.04, 0.05],
    "horizon_years": [30, 40],
}


def _estimate(simulations: int = 800) -> dict[str, object]:
    return {
        "study_name": "Test Study",
        "simulations": simulations,
        "run_bytes": 1000,
        "batch_units": 2,
        "batch_bytes": 500,
        "batches": 2,
        "workers": 2,
    }


def test_preview_returns_estimate(client: TestClient, service: FakeService) -> None:
    service.read_studies(configurations=8)
    service.answer("POST", "/estimates", _estimate(800))
    response = client.post("/api/v1/study/preview", json=PAYLOAD)
    assert response.status_code == 200
    data = response.json()
    assert data["study_name"] == "Test Study"
    assert data["num_parameter_configs"] == 8
    assert data["total_simulation_units"] == 800
    assert data["initial_wealth"] == "1000000.00"
    assert len(data["parameter_axes"]) == 3
    assert "data_dir" not in data
    assert service.requests[-1].path == "/estimates"


def test_preview_with_optional_targets(client: TestClient, service: FakeService) -> None:
    service.read_studies()
    service.answer("POST", "/estimates", _estimate(4))
    response = client.post(
        "/api/v1/study/preview",
        json={**PAYLOAD, "final_value_target_values": [100000.0, 200000.0]},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["final_value_target_values"] == [100000.0, 200000.0]
    assert len(data["parameter_axes"]) == 4


@pytest.mark.parametrize(
    ("workers", "batches", "batch_bytes", "expected_workers", "expected_memory"),
    [
        (8, 3, 4096, 3, 12288),
        (2, 5, 3072, 2, 6144),
    ],
)
def test_preview_caps_workers_to_batches_for_memory_estimate(client: TestClient,
    service: FakeService,
    workers: int,
    batches: int,
    batch_bytes: int,
    expected_workers: int,
    expected_memory: int) -> None:
    service.read_studies()
    service.answer(
        "POST",
        "/estimates",
        _estimate()
        | {"workers": workers, "batches": batches, "batch_bytes": batch_bytes},
    )

    response = client.post("/api/v1/study/preview", json=PAYLOAD)

    assert response.status_code == 200
    assert response.json()["workers"] == expected_workers
    assert response.json()["worker_bytes"] == batch_bytes
    assert response.json()["memory_bytes"] == expected_memory


def test_preview_core_error_is_400(client: TestClient, service: FakeService) -> None:
    service.refuse("POST", "/definitions", 400, "unknown allocation policy")
    response = client.post(
        "/api/v1/study/preview",
        json={**PAYLOAD, "allocation_policy_type": "INVALID_TYPE"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "PLAN_BUILD_FAILED"


def test_preview_service_error_keeps_envelope(client: TestClient, service: FakeService) -> None:
    service.read_studies()
    service.refuse("POST", "/estimates", 422, "the study cannot run")
    response = client.post("/api/v1/study/preview", json=PAYLOAD)
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == {
        "code": "some_code",
        "message": "the study cannot run",
    }


def test_preview_invalid_payload(client: TestClient) -> None:
    response = client.post("/api/v1/study/preview", json="not a dict")
    assert response.status_code == 422


def test_preview_service_stopped_is_503(
) -> None:
    from fbf.ui.main import create_app
    from fbf.ui.settings import Settings

    app = create_app(Settings(api_url="http://127.0.0.1:1"))
    with TestClient(app, base_url="http://localhost") as stopped:
        response = stopped.post("/api/v1/study/preview", json=PAYLOAD)
    assert response.status_code == 503
    assert response.json()["detail"]["error"]["code"] == "service_unavailable"
