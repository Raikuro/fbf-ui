"""API tests for the SWR optimization endpoints."""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import UUID, FakeService, definition_answer, run_answer

RATES = [Decimal(index) / Decimal(1000) for index in range(101)]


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
        "mean_final_wealth": "500000",
        "worst_drawdown": 0.35,
        "mean_max_drawdown": 0.2,
        "currency": "EUR",
    }


def _results() -> dict[str, object]:
    configurations = []
    for index in range(len(RATES)):
        configurations.append(_configuration(index, "0"))
        configurations.append(_configuration(index, "1"))
    return {
        "complete": True,
        "cohorts": configurations[0]["simulations"],
        "configurations": configurations,
    }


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
    study = {"metadata": {"name": "SWR Optimization"}}
    service.answer("POST", "/definitions", definition_answer(study, "the search"))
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
    assert [request.path for request in service.requests] == ["/definitions", "/runs"]
    sent = json.loads(service.requests[0].body)
    assert sent == {
        "study": {
            "metadata": {"name": "SWR Optimization", "version": "1.0"},
            "allocation_policy": {
                "type": "ConstantAllocationPolicy",
                "equity_allocation": ["0.75"],
            },
            "withdrawal_policy": {
                "type": "FixedRealWithdrawalPolicy",
                "withdrawal_rate": ["0"],
            },
            "cohorts": {"horizon_years": [30]},
            "final_value_target": ["0", "1"],
        },
        "initial_wealth": "500000",
        "search_rates": True,
    }
    assert service.requests[1].body == b"the search"


def test_start_optimization_refused_study_is_400(
    client: TestClient, service: FakeService
) -> None:
    service.refuse("POST", "/definitions", 400, "the horizon is too long")
    response = client.post(
        "/api/v1/optimize", json={"equity_allocation": "0.75", "horizon_years": 60}
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"] == {
        "code": "INVALID_STUDY",
        "message": "the horizon is too long",
    }
    assert [request.path for request in service.requests] == ["/definitions"]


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


def test_optimize_result_returns_curve_data(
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
    assert data["preservation_probability"] == 1.0
    assert data["percentiles"] == {"p10": 1500000.0, "p50": 1500000.0, "p90": 1500000.0}
    assert len(data["bins"]) == 21
    assert data["bins"][-1] == {
        "label": "≥ 1.5M", "lower": 1500000.0, "upper": None, "count": 1, "share": 1.0
    }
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


def test_optimize_request_limits_and_unknown_fields(
    client: TestClient, service: FakeService
) -> None:
    bad_payloads = [
        {"equity_allocation": "-0.01", "horizon_years": 30},
        {"equity_allocation": "1.01", "horizon_years": 30},
        {"equity_allocation": "0.75", "horizon_years": 0},
        {"equity_allocation": "0.75", "horizon_years": 61},
        {"equity_allocation": "0.75", "horizon_years": 30, "rate_min": 0.01},
        {"equity_allocation": "NaN", "horizon_years": 30},
        {"equity_allocation": "1e-999999999", "horizon_years": 30},
        {"equity_allocation": "0." + "1" * 40, "horizon_years": 30},
        {"equity_allocation": "0.75", "horizon_years": 30, "initial_wealth": "0"},
        {"equity_allocation": "0.75", "horizon_years": 30, "initial_wealth": "1e13"},
    ]
    for payload in bad_payloads:
        response = client.post("/api/v1/optimize", json=payload)
        assert response.status_code == 422, payload
    assert service.requests == []


def test_distribution_accepts_decimal_written_with_extra_zero(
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
        f"/api/v1/optimize/{UUID}/distribution",
        params={"withdrawal_rate": "0.0400"},
    )
    assert response.status_code == 200
    assert response.json()["withdrawal_rate"] == 0.04


def _answer_search(
    service: FakeService, results: dict[str, Any], rates: dict[str, Any] | None = None
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", results)
    service.answer("GET", f"/runs/{UUID}/highest-rates", rates or _highest_rates())
    service.answer("GET", f"/runs/{UUID}/definition", _definition())


def test_points_are_in_order_and_keep_each_criterion(
    client: TestClient, service: FakeService
) -> None:
    results = _results()
    configurations = results["configurations"]
    assert isinstance(configurations, list)
    configurations.reverse()
    for item in configurations:  # as the service writes them
        item["parameters"]["final_value_target"] += ".0"
    _answer_search(service, results)

    points = client.get(f"/api/v1/optimize/{UUID}/result").json()["result"]["points"]

    assert [point["withdrawal_rate"] for point in points] == [float(rate) for rate in RATES]
    assert {point["depletion_success_rate"] for point in points} == {0.5}
    assert [point["preservation_success_rate"] for point in points] == [1.0] * 41 + [0.5] * 60


def test_all_the_rates_reach_the_target(client: TestClient, service: FakeService) -> None:
    rates: dict[str, Any] = _highest_rates()
    rates["rates"][0] |= {"withdrawal_rate": "0.1", "next_rate": None, "successes": 9}
    _answer_search(service, _results(), rates)
    solution = client.get(f"/api/v1/optimize/{UUID}/result").json()["result"]["solutions"][0]
    assert solution == {
        "criterion": "depletion",
        "status": "at_range_maximum",
        "withdrawal_rate": 0.1,
        "success_rate": 0.9,
    }


def test_each_criterion_has_its_own_highest_rate(
    client: TestClient, service: FakeService
) -> None:
    rates: dict[str, Any] = _highest_rates()
    rates["rates"][1] |= {"withdrawal_rate": "0.03", "next_rate": "0.031", "successes": 10}
    rates["rates"].reverse()
    _answer_search(service, _results(), rates)
    solutions = client.get(f"/api/v1/optimize/{UUID}/result").json()["result"]["solutions"]
    assert [(item["criterion"], item["withdrawal_rate"]) for item in solutions] == [
        ("depletion", 0.04),
        ("preservation", 0.03),
    ]


def test_the_precision_is_the_step_of_the_run(
    client: TestClient, service: FakeService
) -> None:
    results: dict[str, Any] = _results()
    results["configurations"] = [
        item
        for item in results["configurations"]
        if item["parameters"]["withdrawal_rate"] in ("0.03", "0.04")
    ]
    _answer_search(service, results)
    result = client.get(f"/api/v1/optimize/{UUID}/result").json()["result"]
    assert result["precision"] == 0.01


def test_the_target_is_a_parameter_of_the_result(
    client: TestClient, service: FakeService
) -> None:
    _answer_search(service, _results())
    path = f"/api/v1/optimize/{UUID}/result?target_success_rate="
    for bad in ("0", "1.01", "NaN", "0.1234567"):
        assert client.get(path + bad).status_code == 422
    assert service.requests == []
    assert client.get(path + "0.875").json()["result"]["target_success_rate"] == 0.875
    (asked,) = [item for item in service.requests if item.path.endswith("/highest-rates")]
    assert asked.query == {"target": "0.875"}


def _change(index: int, name: str, value: object) -> Callable[[list[Any]], None]:
    def change(configurations: list[Any]) -> None:
        configurations[index]["parameters"][name] = value

    return change


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_change(0, "equity_allocation", "0.5"), id="two allocations"),
        pytest.param(_change(0, "horizon_years", 40), id="two horizons"),
        pytest.param(_change(0, "expense_ratio", "0.01"), id="another parameter varies"),
        pytest.param(lambda items: items.pop(), id="a rate without one criterion"),
        pytest.param(lambda items: items.__delitem__(slice(1, None, 2)), id="one criterion"),
        pytest.param(lambda items: items.clear(), id="no configurations"),
        pytest.param(lambda items: items.__delitem__(slice(2, None)), id="one rate"),
    ],
)
def test_a_run_that_is_not_a_search(
    client: TestClient, service: FakeService, change: Callable[[list[Any]], None]
) -> None:
    results: dict[str, Any] = _results()
    change(results["configurations"])
    _answer_search(service, results)
    for path in ("result", "distribution?withdrawal_rate=0.04"):
        response = client.get(f"/api/v1/optimize/{UUID}/{path}")
        assert response.status_code == 409
        assert response.json()["detail"]["error"]["code"] == "NOT_A_RATE_SEARCH"
