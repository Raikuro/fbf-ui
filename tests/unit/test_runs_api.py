"""API tests for runs, results, statistics, grids, and trajectories."""

from __future__ import annotations

from fastapi.testclient import TestClient
from support import UUID, FakeService, run_answer

CONFIG_PAYLOAD = {
    "name": "Test study",
    "allocation_policy_type": "ConstantAllocationPolicy",
    "allocation_policy_values": [0.6],
    "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
    "withdrawal_policy_values": [0.04],
    "horizon_years": [30],
}


def _configuration(**changes: object) -> dict[str, object]:
    return {
        "configuration_index": 0,
        "parameters": {
            "equity_allocation": "0.6",
            "withdrawal_rate": "0.04",
            "horizon_years": 30,
        },
        "simulations": 2,
        "successes": 1,
        "lowest_final_wealth": "0",
        "median_final_wealth": "500000",
        "highest_final_wealth": "1000000",
        "currency": "EUR",
    } | changes


def _results_payload(**changes: object) -> dict[str, object]:
    return {
        "complete": True,
        "configurations": [_configuration()],
    } | changes


def _outcome(**changes: object) -> dict[str, object]:
    return {
        "configuration_index": 0,
        "cohort_index": 0,
        "cohort_date": "2000-01-01",
        "success": True,
        "failure_month": None,
        "failure_state": None,
        "final_wealth": "1000000.00",
        "max_drawdown": 0.1,
        "months_simulated": 361,
    } | changes


def test_create_and_get_and_cancel_run(
    client: TestClient, service: FakeService
) -> None:
    service.answer("POST", "/runs", run_answer(), 202)
    response = client.post("/api/v1/runs", json=CONFIG_PAYLOAD)
    assert response.status_code == 201
    assert response.json()["uuid"] == UUID
    assert service.requests[0].path == "/runs"
    assert b"Test study" in service.requests[0].body

    service.answer("GET", f"/runs/{UUID}", run_answer(state="running", batches_completed=4))
    response = client.get(f"/api/v1/runs/{UUID}")
    assert response.status_code == 200
    assert response.json()["state"] == "running"
    assert response.json()["progress_percentage"] == 50.0

    service.answer("POST", f"/runs/{UUID}/cancel", run_answer(state="cancelled"))
    response = client.post(f"/api/v1/runs/{UUID}/cancel")
    assert response.status_code == 200
    assert response.json()["state"] == "cancelled"


def test_list_runs_sends_filters(
    client: TestClient, service: FakeService
) -> None:
    service.answer(
        "GET",
        "/runs",
        {"runs": [run_answer()], "next": UUID},
    )
    response = client.get(
        "/api/v1/runs", params={"state": "running", "before": UUID}
    )
    assert response.status_code == 200
    assert response.json()["next"] == UUID
    assert service.requests[0].query == {
        "limit": "50",
        "state": "running",
        "before": UUID,
    }


def test_results_endpoint(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    response = client.get(f"/api/v1/runs/{UUID}/results")
    assert response.status_code == 200
    data = response.json()
    assert data["currency"] == "EUR"
    assert data["configurations"][0]["success_rate"] == 0.5


def test_statistics_endpoint(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {
            "complete": True,
            "outcomes": [
                _outcome(),
                _outcome(success=False, failure_month=24, final_wealth="0"),
            ],
            "next": None,
        },
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/statistics")
    assert response.status_code == 200
    data = response.json()
    assert data["run_id"] == UUID
    assert data["total_units"] == 2
    assert data["success_count"] == 1
    assert data["failure_count"] == 1
    assert data["failure_months"]["histogram"] == [{"month": 24, "count": 1}]
    assert data["notable_cohorts"]["lowest"] == 0


def test_cohort_grid_endpoint(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome()], "next": None},
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/cohort-grid")
    assert response.status_code == 200
    data = response.json()
    assert data["cohorts"] == ["2000-01-01"]
    assert data["horizons"] == [30]
    assert data["grid"]["success"] == [[True]]
    assert "horizon_years" not in data["parameters"]


def test_trajectory_endpoint(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/trajectories",
        {
            "configuration_index": 0,
            "first_cohort": 0,
            "cohorts": [
                {
                    "cohort_index": 0,
                    "cohort_date": "2000-01-01",
                    "outcome": _outcome(),
                    "months": [{"date": "2000-01-01", "wealth": "1000000.00"}],
                }
            ],
        },
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/trajectories/0")
    assert response.status_code == 200
    data = response.json()
    assert data["configuration_index"] == 0
    assert data["months"] == [{"date": "2000-01-01", "wealth": 1000000.0}]


def test_missing_configuration_is_404(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    response = client.get(f"/api/v1/runs/{UUID}/configurations/9/statistics")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "CONFIGURATION_NOT_FOUND"
