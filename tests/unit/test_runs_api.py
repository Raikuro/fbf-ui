"""API tests for runs, results, statistics, grids, and trajectories."""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from support import UUID, FakeService, definition_answer, run_answer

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
        "mean_final_wealth": "500000",
        "worst_drawdown": 0.35,
        "mean_max_drawdown": 0.2,
        "currency": "EUR",
    } | changes


def _results_payload(**changes: object) -> dict[str, object]:
    return {
        "complete": True,
        "cohorts": 2,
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
    service.read_studies()
    service.answer("POST", "/runs", run_answer(), 202)
    response = client.post("/api/v1/runs", json=CONFIG_PAYLOAD)
    assert response.status_code == 201
    assert response.json()["uuid"] == UUID
    assert service.requests[-1].path == "/runs"
    assert b"Test study" in service.requests[-1].body

    service.answer("GET", f"/runs/{UUID}", run_answer(state="running", batches_completed=4))
    response = client.get(f"/api/v1/runs/{UUID}")
    assert response.status_code == 200
    assert response.json()["state"] == "running"
    assert response.json()["progress_percentage"] == 50.0

    service.answer("POST", f"/runs/{UUID}/cancel", run_answer(state="cancelled"))
    response = client.post(f"/api/v1/runs/{UUID}/cancel")
    assert response.status_code == 200
    assert response.json()["state"] == "cancelled"


def test_delete_run_returns_204(client: TestClient, service: FakeService) -> None:
    service.answer("DELETE", f"/runs/{UUID}", None, 204)
    response = client.delete(f"/api/v1/runs/{UUID}")
    assert response.status_code == 204
    assert response.content == b""
    assert [(request.method, request.path) for request in service.requests] == [
        ("DELETE", f"/runs/{UUID}")
    ]


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (404, "RUN_NOT_FOUND", "Unknown run"),
        (409, "RUN_NOT_ALLOWED", "The run is still active"),
    ],
)
def test_delete_run_passes_service_errors(
    client: TestClient,
    service: FakeService,
    status: int,
    code: str,
    message: str,
) -> None:
    service.answer(
        "DELETE",
        f"/runs/{UUID}",
        {"error": {"code": code, "message": message}},
        status,
    )
    response = client.delete(f"/api/v1/runs/{UUID}")
    assert response.status_code == status
    assert response.json()["detail"]["error"] == {"code": code, "message": message}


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
    assert data["cohorts"] == 2
    assert data["configurations"][0]["success_rate"] == 0.5


def test_results_start_conditions_keep_their_order(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload(cohorts=1))
    response = client.get(
        f"/api/v1/runs/{UUID}/results",
        params=[
            ("start", "cape>20"),
            ("start", "cape<30"),
            ("start", "drawdown<=0.1"),
        ],
    )
    assert response.status_code == 200
    assert response.json()["cohorts"] == 1
    assert service.requests[-1].query_items == (
        ("start", "cape>20"),
        ("start", "cape<30"),
        ("start", "drawdown<=0.1"),
    )


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (422, "no_matching_cohorts", "No cohorts start in that state of the market"),
        (422, "validation_error", "Unsupported condition"),
        (409, "no_start_states", "The run has no start states"),
    ],
)
def test_results_start_errors_keep_code_and_message(
    client: TestClient,
    service: FakeService,
    status: int,
    code: str,
    message: str,
) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        {"error": {"code": code, "message": message}},
        status,
    )
    response = client.get(
        f"/api/v1/runs/{UUID}/results", params={"start": "cape>20"}
    )
    assert response.status_code == status
    assert response.json()["detail"]["error"] == {"code": code, "message": message}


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


def test_notable_cohorts_of_the_configuration_asked(
    client: TestClient, service: FakeService
) -> None:
    configurations = [_configuration(), _configuration(configuration_index=1, simulations=3)]
    service.answer(
        "GET", f"/runs/{UUID}/results", _results_payload(configurations=configurations)
    )
    outcomes = [
        _outcome(configuration_index=1, cohort_index=index, final_wealth=wealth)
        for index, wealth in enumerate(("900", "1000", "50"))
    ]
    service.answer(
        "GET", f"/runs/{UUID}/outcomes", {"complete": True, "outcomes": outcomes, "next": None}
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/1/statistics")
    assert response.json()["notable_cohorts"] == {"lowest": 2, "median": 0, "highest": 1}
    assert service.requests[-1].query["configuration_index"] == "1"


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
    service.answer(
        "GET", f"/runs/{UUID}/outcomes", {"complete": True, "outcomes": [], "next": None}
    )
    grid = client.get(f"/api/v1/runs/{UUID}/configurations/9/cohort-grid")
    assert grid.status_code == 404
    response = client.get(f"/api/v1/runs/{UUID}/configurations/9/statistics")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "CONFIGURATION_NOT_FOUND"


def test_create_sends_the_definition_of_the_service(
    client: TestClient, service: FakeService
) -> None:
    payload: dict[str, Any] = {
        **CONFIG_PAYLOAD,
        "description": "hidden setting",
    }
    payload["source_yaml"] = """\
metadata:
  name: Test study
  description: hidden setting
expense_ratio: 0.005
allocation_policy:
  type: ConstantAllocationPolicy
  equity_allocation: [0.6]
withdrawal_policy:
  type: FixedRealWithdrawalPolicy
  withdrawal_rate: [0.04]
cohorts:
  horizon_years: [30]
"""
    study = yaml.safe_load(payload["source_yaml"])
    read = study | {"metadata": study["metadata"] | {"version": ""}}
    service.answer("POST", "/definitions", definition_answer(read, "the text"))
    service.answer("POST", "/runs", run_answer())
    response = client.post("/api/v1/runs", json=payload)
    assert response.status_code == 201
    assert [request.path for request in service.requests[-2:]] == ["/definitions", "/runs"]
    assert json.loads(service.requests[-2].body) == {
        "study": study,
        "initial_wealth": "1000000",
        "search_rates": False,
    }
    assert service.requests[-1].body == b"the text"


def test_invalid_study_is_400_and_sends_nothing(
    client: TestClient, service: FakeService
) -> None:
    service.refuse("POST", "/definitions", 400, "unknown allocation policy")
    response = client.post(
        "/api/v1/runs",
        json={**CONFIG_PAYLOAD, "allocation_policy_type": "INVALID_TYPE"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"] == {
        "code": "INVALID_STUDY",
        "message": "unknown allocation policy",
    }
    assert [request.path for request in service.requests] == ["/definitions"]


def test_progress_for_zero_batches(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(batches_total=0, batches_completed=0))
    response = client.get(f"/api/v1/runs/{UUID}")
    assert response.status_code == 200
    assert response.json()["progress_percentage"] == 0.0


def test_bad_uuid_is_422_and_sends_nothing(
    client: TestClient, service: FakeService
) -> None:
    response = client.get("/api/v1/runs/not-a-uuid")
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert service.requests == []


def test_unknown_run_is_404(client: TestClient, service: FakeService) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}",
        {"error": {"code": "RUN_NOT_FOUND", "message": "Unknown run"}},
        404,
    )
    response = client.get(f"/api/v1/runs/{UUID}")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "RUN_NOT_FOUND"


def test_cancel_finished_run_is_409(client: TestClient, service: FakeService) -> None:
    service.answer(
        "POST",
        f"/runs/{UUID}/cancel",
        {"error": {"code": "RUN_FINISHED", "message": "The run is finished"}},
        409,
    )
    response = client.post(f"/api/v1/runs/{UUID}/cancel")
    assert response.status_code == 409
    assert response.json()["detail"]["error"]["code"] == "RUN_FINISHED"


@pytest.mark.parametrize(
    ("action", "state"),
    [("pause", "paused"), ("resume", "running")],
)
def test_pause_and_resume_post_to_service_and_return_run(
    client: TestClient, service: FakeService, action: str, state: str
) -> None:
    service.answer("POST", f"/runs/{UUID}/{action}", run_answer(state=state))

    response = client.post(f"/api/v1/runs/{UUID}/{action}")

    assert response.status_code == 200
    assert response.json()["uuid"] == UUID
    assert response.json()["state"] == state
    assert [(request.method, request.path) for request in service.requests] == [
        ("POST", f"/runs/{UUID}/{action}")
    ]


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_pause_and_resume_service_conflict_is_preserved(
    client: TestClient, service: FakeService, action: str
) -> None:
    service.answer(
        "POST",
        f"/runs/{UUID}/{action}",
        {"error": {"code": "RUN_NOT_ALLOWED", "message": "This action is not allowed"}},
        409,
    )

    response = client.post(f"/api/v1/runs/{UUID}/{action}")

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == {
        "code": "RUN_NOT_ALLOWED",
        "message": "This action is not allowed",
    }
    assert [(request.method, request.path) for request in service.requests] == [
        ("POST", f"/runs/{UUID}/{action}")
    ]


@pytest.mark.parametrize("action", ["pause", "resume"])
def test_pause_and_resume_bad_uuid_is_422_without_service_request(
    client: TestClient, service: FakeService, action: str
) -> None:
    response = client.post(f"/api/v1/runs/not-a-uuid/{action}")

    assert response.status_code == 422
    assert service.requests == []


def test_statistics_are_calculated_by_hand(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {
            "complete": True,
            "outcomes": [
                _outcome(final_wealth="0", success=False, failure_month=12, max_drawdown=None),
                _outcome(final_wealth="100", success=True, failure_month=None, max_drawdown=0.25),
                _outcome(final_wealth="300", success=True, failure_month=None, max_drawdown=0.75),
                _outcome(final_wealth="600", success=True, failure_month=None, max_drawdown=0.50),
            ],
            "next": None,
        },
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/statistics")
    assert response.status_code == 200
    data = response.json()
    assert data["terminal_wealth"] == {
        "min": 0.0,
        "max": 600.0,
        "median": 200.0,
        "p10": pytest.approx(30.0),
        "p25": 75.0,
        "p75": 375.0,
        "p90": pytest.approx(510.0),
    }
    assert data["failure_months"]["histogram"] == [{"month": 12, "count": 1}]


def test_notable_cohorts_lowest_is_earliest_depletion(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {
            "complete": True,
            "outcomes": [
                _outcome(
                    cohort_index=0, cohort_date="2000-01-01",
                    final_wealth="0", success=False, failure_month=48,
                ),
                _outcome(
                    cohort_index=1, cohort_date="2001-01-01",
                    final_wealth="0", success=False, failure_month=12,
                ),
                _outcome(
                    cohort_index=2, cohort_date="2002-01-01",
                    final_wealth="100", success=True,
                ),
            ],
            "next": None,
        },
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/statistics")
    assert response.status_code == 200
    assert response.json()["notable_cohorts"]["lowest"] == 1


def test_precise_wealth_strings_order_before_float_conversion(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    low = "100000000000000000000000000001"
    high = "100000000000000000000000000002"
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {
            "complete": True,
            "outcomes": [
                _outcome(cohort_index=0, final_wealth=high),
                _outcome(cohort_index=1, final_wealth=low),
            ],
            "next": None,
        },
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/statistics")
    assert response.status_code == 200
    assert response.json()["notable_cohorts"]["lowest"] == 1
    assert response.json()["notable_cohorts"]["highest"] == 0


def test_one_cohort_grid(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(cohort_index=0)], "next": None},
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/cohort-grid")
    assert response.status_code == 200
    data = response.json()
    assert data["cohorts"] == ["2000-01-01"]
    assert data["horizons"] == [30]
    assert data["total_units"] == 1


def test_grid_of_two_horizons(
    client: TestClient, service: FakeService
) -> None:
    c30 = _configuration(configuration_index=0, parameters={
        "equity_allocation": "0.6", "horizon_years": 30
    })
    other = _configuration(configuration_index=2, parameters={
        "equity_allocation": "0.8", "horizon_years": 30
    })
    c40 = _configuration(configuration_index=1, parameters={
        "equity_allocation": "0.6", "horizon_years": 40
    })
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        _results_payload(configurations=[c40, other, c30]),
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [
            _outcome(cohort_index=0, cohort_date="2000-01-01", success=True, final_wealth="100")
        ], "next": None},
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [
            _outcome(
                cohort_index=0,
                cohort_date="2000-01-01",
                success=False,
                failure_month=12,
                final_wealth="0",
            ),
            _outcome(cohort_index=1, cohort_date="2001-01-01", success=True, final_wealth="200")
        ], "next": None},
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/cohort-grid")
    assert response.status_code == 200
    data = response.json()
    asked = [item.query for item in service.requests if item.path.endswith("/outcomes")]
    assert [query["configuration_index"] for query in asked] == ["0", "1"]
    assert data["horizons"] == [30, 40]
    assert data["cohorts"] == ["2000-01-01", "2001-01-01"]
    assert data["grid"]["success"] == [[True, False], [None, True]]
    assert data["grid"]["terminal_wealth"] == [[100.0, 0.0], [None, 200.0]]
    assert data["total_units"] == 3
    assert data["success_count"] == 2
    assert data["failure_count"] == 1


def test_grid_rejects_configuration_without_horizon(
    client: TestClient, service: FakeService
) -> None:
    configuration = _configuration(
        configuration_index=0,
        parameters={"equity_allocation": "0.6"},
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        _results_payload(configurations=[configuration]),
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/cohort-grid")
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "INVALID_PARAMETERS"


def test_grid_rejects_configuration_with_no_simulations(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results_payload())
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [], "next": None},
    )
    response = client.get(f"/api/v1/runs/{UUID}/configurations/0/cohort-grid")
    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "CONFIGURATION_NOT_FOUND"


def test_service_stopped_is_503_in_routes() -> None:
    from fbf.ui.main import create_app
    from fbf.ui.settings import Settings

    app = create_app(Settings(api_url="http://127.0.0.1:1"))
    with TestClient(app, base_url="http://localhost") as stopped:
        routes = [
            ("get", "/api/v1/runs"),
            ("post", f"/api/v1/runs/{UUID}/cancel"),
            ("get", f"/api/v1/runs/{UUID}"),
            ("get", f"/api/v1/optimize/{UUID}/result"),
            ("get", f"/api/v1/optimize/{UUID}/distribution?withdrawal_rate=0.04"),
            ("get", f"/api/v1/runs/{UUID}/results"),
            ("get", f"/api/v1/runs/{UUID}/configurations/0/statistics"),
            ("get", f"/api/v1/runs/{UUID}/configurations/0/cohort-grid"),
            ("get", f"/api/v1/runs/{UUID}/configurations/0/trajectories/0"),
        ]
        answers = [getattr(stopped, method)(path) for method, path in routes]
        answers.append(stopped.post("/api/v1/runs", json=CONFIG_PAYLOAD))
        search = {"equity_allocation": "0.75", "horizon_years": 30}
        answers.append(stopped.post("/api/v1/optimize", json=search))
        for response in answers:
            assert response.status_code == 503
            assert response.json()["detail"]["error"]["code"] == "service_unavailable"


def test_same_request_makes_two_service_requests(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer())
    service.answer("GET", f"/runs/{UUID}", run_answer(study_name="Second"))
    first = client.get(f"/api/v1/runs/{UUID}")
    second = client.get(f"/api/v1/runs/{UUID}")
    assert first.status_code == 200
    assert second.status_code == 200
    assert len(service.requests) == 2


def test_trajectory_changed_error_is_preserved(
    client: TestClient, service: FakeService
) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}/trajectories",
        {"error": {"code": "trajectories_changed", "message": "The trajectories changed"}},
        409,
    )
    response = client.get(
        f"/api/v1/runs/{UUID}/configurations/0/trajectories/0"
    )
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == {
        "code": "trajectories_changed",
        "message": "The trajectories changed",
    }
