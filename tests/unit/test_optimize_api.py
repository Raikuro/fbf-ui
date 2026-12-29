"""API tests for the SWR optimization endpoints."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from support import UUID, FakeService, run_answer

RATES = [Decimal(index) / Decimal("1000") for index in range(101)]


def _configuration(rate_index: int, target: str) -> dict[str, object]:
    index = rate_index * 2 + (1 if target == "1" else 0)
    return {
        "configuration_index": index,
        "parameters": {
            "equity_allocation": "0.75",
            "horizon_years": 30,
            "withdrawal_rate": str(RATES[rate_index]),
            "final_value_target": target,
        },
        "simulations": 10,
        "successes": 10 if target == "1" and rate_index <= 40 else 5,
        "lowest_final_wealth": "0",
        "median_final_wealth": "500000",
        "highest_final_wealth": "1000000",
        "currency": "EUR",
    }


def _results() -> dict[str, object]:
    configurations = []
    for index in range(len(RATES)):
        configurations.append(_configuration(index, "0"))
        configurations.append(_configuration(index, "1"))
    return {"complete": True, "configurations": configurations}


def _highest_rates() -> dict[str, object]:
    return {
        "target": "0.95",
        "rates": [
            {
                "parameters": {
                    "equity_allocation": "0.75",
                    "horizon_years": 30,
                    "final_value_target": "0",
                },
                "withdrawal_rate": "0.04",
                "next_rate": "0.041",
                "configuration_index": 80,
                "simulations": 10,
                "successes": 10,
            },
            {
                "parameters": {
                    "equity_allocation": "0.75",
                    "horizon_years": 30,
                    "final_value_target": "1",
                },
                "withdrawal_rate": None,
                "next_rate": "0",
                "configuration_index": None,
                "simulations": 10,
                "successes": None,
            },
        ],
    }


def _definition() -> dict[str, object]:
    return {"initial_wealth": {"amount": "500000", "currency": "EUR"}}


def _outcome() -> dict[str, object]:
    return {
        "configuration_index": 80,
        "cohort_index": 0,
        "cohort_date": "2000-01-01",
        "success": True,
        "failure_month": None,
        "failure_state": None,
        "final_wealth": "1500000",
        "max_drawdown": 0.1,
        "months_simulated": 361,
    }


def test_start_optimization_submits_search_study(
    client: TestClient, service: FakeService
) -> None:
    service.answer("POST", "/runs", run_answer(study_name="SWR Optimization"), 202)
    response = client.post(
        "/api/v1/optimize",
        json={
            "equity_allocation": "0.75",
            "horizon_years": 30,
            "initial_wealth": "500000",
        },
    )
    assert response.status_code == 201
    assert response.json()["uuid"] == UUID
    body = service.requests[0].body.decode()
    assert "SWR Optimization" in body
    assert "FixedRealWithdrawalPolicy" in body
    assert "0.001" in body
    assert "0.1" in body


def test_start_optimization_rejects_extra_fields(client: TestClient) -> None:
    response = client.post(
        "/api/v1/optimize",
        json={
            "equity_allocation": "0.75",
            "horizon_years": 30,
            "target_success_rate": "0.95",
        },
    )
    assert response.status_code == 422


def test_optimize_result_builds_curve_chart(
    client: TestClient, service: FakeService
) -> None:
    completed = run_answer(
        state="completed",
        finished_at="2026-01-01T00:02:00+00:00",
    )
    service.answer("GET", f"/runs/{UUID}", completed)
    service.answer("GET", f"/runs/{UUID}/results", _results())
    service.answer("GET", f"/runs/{UUID}/highest-rates", _highest_rates())
    service.answer("GET", f"/runs/{UUID}/definition", _definition())
    response = client.get(f"/api/v1/optimize/{UUID}/result")
    assert response.status_code == 200
    data = response.json()
    assert data["result"]["run_id"] == UUID
    assert data["result"]["precision"] == 0.001
    assert len(data["result"]["points"]) == 101
    assert [s["status"] for s in data["result"]["solutions"]] == ["found", "none"]
    assert data["chart"]["reproducibility"]["definition_hash"] == "d" * 64
    assert data["chart"]["reproducibility"]["finished_at"] == "2026-01-01T00:02:00+00:00"
    assert service.requests[2].query == {"target": "0.95"}


def test_optimize_distribution_uses_decimal_rate(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome()], "next": None},
    )
    response = client.get(
        f"/api/v1/optimize/{UUID}/distribution", params={"withdrawal_rate": "0.04"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["withdrawal_rate"] == 0.04
    assert data["total_cohorts"] == 10
    assert data["depletion_probability"] == 0.5
    assert data["percentiles"] == {"p10": 1500000.0, "p50": 1500000.0, "p90": 1500000.0}
    assert service.requests[-1].query["configuration_index"] == "80"


def test_optimize_rate_not_in_grid(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results())
    response = client.get(
        f"/api/v1/optimize/{UUID}/distribution",
        params={"withdrawal_rate": "0.0005"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "RATE_NOT_IN_GRID"


def test_optimize_requires_completed_run(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="running"))
    response = client.get(f"/api/v1/optimize/{UUID}/result")
    assert response.status_code == 409
    assert response.json()["detail"]["error"]["code"] == "RESULT_NOT_READY"


def test_optimize_rejects_incomplete_or_wrong_results(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        {"complete": False, "configurations": _results()["configurations"]},
    )
    response = client.get(f"/api/v1/optimize/{UUID}/result")
    assert response.status_code == 409
    assert response.json()["detail"]["error"]["code"] == "NOT_A_RATE_SEARCH"

    wrong = _results()
    configurations = wrong["configurations"]
    assert isinstance(configurations, list)
    configurations[0]["parameters"]["equity_allocation"] = "0.5"
    service.answer("GET", f"/runs/{UUID}/results", wrong)
    response = client.get(f"/api/v1/optimize/{UUID}/result")
    assert response.status_code == 409
    assert response.json()["detail"]["error"]["code"] == "NOT_A_RATE_SEARCH"
