"""API tests for configuration comparisons."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from support import UUID, FakeService, run_answer

OTHER_UUID = "22222222-2222-4222-8222-222222222222"


def _configuration(
    index: int, parameters: dict[str, int | bool | str], **changes: Any
) -> dict[str, Any]:
    return {
        "configuration_index": index,
        "parameters": parameters,
        "simulations": 10,
        "successes": 8,
        "lowest_final_wealth": "100000",
        "median_final_wealth": "500000",
        "highest_final_wealth": "1000000",
        "mean_final_wealth": "550000",
        "worst_drawdown": 0.35,
        "mean_max_drawdown": 0.2,
        "currency": "EUR",
    } | changes


def _results(configurations: list[dict[str, Any]]) -> dict[str, Any]:
    return {"complete": True, "configurations": configurations}


def _outcome(
    index: int, month: str, success: bool, cohort_index: int
) -> dict[str, Any]:
    return {
        "configuration_index": index,
        "cohort_index": cohort_index,
        "cohort_date": f"{month}-01",
        "success": success,
        "failure_month": None if success else 120,
        "failure_state": None if success else "depleted",
        "final_wealth": "1000000" if success else "0",
        "max_drawdown": 0.1,
        "months_simulated": 361,
    }


def test_compare_configurations_answer(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        _results(
            [
                _configuration(
                    0,
                    {
                        "equity_allocation": "0.6",
                        "withdrawal_rate": "0.04",
                    },
                ),
                _configuration(
                    1,
                    {
                        "equity_allocation": "0.6",
                        "withdrawal_rate": "0.05",
                    },
                    successes=5,
                    success_rate=0.5,
                ),
            ]
        ),
    )
    response = client.get(
        "/api/v1/compare",
        params=[("c", f"{UUID}:0"), ("c", f"{UUID}:1")],
    )

    assert response.status_code == 200
    assert response.json() == {
        "currency": "EUR",
        "configurations": [
            {
                "run_id": UUID,
                "study_name": "Test study",
                "configuration": {
                    "configuration_index": 0,
                    "parameters": {
                        "equity_allocation": "0.6",
                        "withdrawal_rate": "0.04",
                    },
                    "simulations": 10,
                    "successes": 8,
                    "success_rate": 0.8,
                    "lowest_final_wealth": "100000",
                    "median_final_wealth": "500000",
                    "highest_final_wealth": "1000000",
                    "mean_final_wealth": "550000",
                    "worst_drawdown": 0.35,
                    "mean_max_drawdown": 0.2,
                },
            },
            {
                "run_id": UUID,
                "study_name": "Test study",
                "configuration": {
                    "configuration_index": 1,
                    "parameters": {
                        "equity_allocation": "0.6",
                        "withdrawal_rate": "0.05",
                    },
                    "simulations": 10,
                    "successes": 5,
                    "success_rate": 0.5,
                    "lowest_final_wealth": "100000",
                    "median_final_wealth": "500000",
                    "highest_final_wealth": "1000000",
                    "mean_final_wealth": "550000",
                    "worst_drawdown": 0.35,
                    "mean_max_drawdown": 0.2,
                },
            },
        ],
        "different_parameters": [
            {"name": "withdrawal_rate", "values": ["0.04", "0.05"]}
        ],
        "warnings": [],
    }
    assert [request.path for request in service.requests] == [
        f"/runs/{UUID}",
        f"/runs/{UUID}/results",
    ]


def test_compare_reports_all_run_warnings(
    client: TestClient, service: FakeService
) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}",
        run_answer(state="completed", study_name="First", core_version="1.0"),
    )
    service.answer(
        "GET",
        f"/runs/{OTHER_UUID}",
        run_answer(
            uuid=OTHER_UUID,
            state="completed",
            study_name="Second",
            data_hash="f" * 64,
            core_version="2.0",
        ),
    )
    configuration = _configuration(
        0, {"withdrawal_rate": "0.04"}, success_rate=0.8
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        _results([configuration]),
    )
    service.answer(
        "GET",
        f"/runs/{OTHER_UUID}/results",
        _results([configuration]),
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/definition",
        {
            "config": {
                "expense_ratio": "0.01",
                "withdrawal_policy_type": "FixedReal",
                "name": "First",
                "cohort_dates": ["1966-01-01"],
                "allocation_values": ["0.6"],
            },
            "format_version": 1,
            "initial_wealth": {"amount": "1000000", "currency": "EUR"},
        },
    )
    service.answer(
        "GET",
        f"/runs/{OTHER_UUID}/definition",
        {
            "config": {
                "expense_ratio": "0.02",
                "withdrawal_policy_type": "PercentOfPortfolio",
                "name": "Second",
                "cohort_dates": ["1967-01-01"],
                "allocation_values": ["0.8"],
            },
            "format_version": 1,
            "initial_wealth": {"amount": "500000", "currency": "EUR"},
        },
    )

    response = client.get(
        "/api/v1/compare",
        params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")],
    )

    assert response.status_code == 200
    assert response.json()["warnings"] == [
        {"code": "data", "message": "The runs use different data."},
        {
            "code": "core_version",
            "message": "The runs use different Core versions: 1.0, 2.0.",
        },
        {
            "code": "initial_wealth",
            "message": "The runs use different initial wealth amounts: 1000000, 500000.",
        },
        {
            "code": "settings",
            "message": "The runs use different settings: expense_ratio, withdrawal_policy_type.",
        },
    ]


def test_compare_start_months_answer(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    service.answer_query(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"configuration_index": "0", "limit": "10000"},
        {
            "complete": True,
            "outcomes": [
                _outcome(0, "1966-01", False, 0),
                _outcome(0, "1967-02", True, 1),
                _outcome(0, "1968-03", False, 2),
            ],
            "next": None,
        },
    )
    service.answer_query(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"configuration_index": "1", "limit": "10000"},
        {
            "complete": True,
            "outcomes": [
                _outcome(1, "1966-01", True, 0),
                _outcome(1, "1967-02", False, 1),
            ],
            "next": None,
        },
    )
    response = client.get(
        "/api/v1/compare/start-months",
        params=[("c", f"{UUID}:0"), ("c", f"{UUID}:1")],
    )

    assert response.status_code == 200
    assert response.json() == {
        "start_months": [
            {"month": "1966-01", "cohort_indexes": [0, 0]},
            {"month": "1967-02", "cohort_indexes": [1, 1]},
        ],
        "pairs": [
            {
                "failing": 0,
                "surviving": 1,
                "common": 2,
                "start_months": ["1966-01"],
            },
            {
                "failing": 1,
                "surviving": 0,
                "common": 2,
                "start_months": ["1967-02"],
            },
        ],
        "warnings": [
            {
                "code": "start_months",
                "message": (
                    "The configurations do not have the same start months; "
                    "only common ones are compared."
                ),
            }
        ],
    }


def test_compare_curve_answer(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results([
        _configuration(
            0,
            {
                "equity_allocation": "0.6",
                "withdrawal_rate": "0.05",
                "tax_rate": "0.02",
            },
            successes=4,
            success_rate=0.4,
        ),
        _configuration(
            1,
            {
                "equity_allocation": "0.6",
                "withdrawal_rate": "0.04",
                "tax_rate": "0.02",
            },
        ),
        _configuration(
            2,
            {
                "equity_allocation": "0.8",
                "withdrawal_rate": "0.05",
                "tax_rate": "0.02",
            },
            successes=3,
            success_rate=0.3,
        ),
        _configuration(
            3,
            {
                "equity_allocation": "0.8",
                "withdrawal_rate": "0.04",
                "tax_rate": "0.02",
            },
            successes=7,
            success_rate=0.7,
        ),
        _configuration(
            4,
            {
                "equity_allocation": "0.6",
                "withdrawal_rate": "0.04",
                "tax_rate": "0.03",
            },
        ),
        _configuration(
            5,
            {
                "equity_allocation": "0.8",
                "withdrawal_rate": "0.04",
                "tax_rate": "0.03",
            },
        ),
    ]))
    response = client.get(
        "/api/v1/compare/curve", params={"run": UUID, "index": 0}
    )

    assert response.status_code == 200
    assert response.json() == {
        "x_parameters": ["equity_allocation", "withdrawal_rate", "tax_rate"],
        "line_parameters": ["equity_allocation", "withdrawal_rate", "tax_rate"],
        "x": "withdrawal_rate",
        "line": "equity_allocation",
        "fixed": {"tax_rate": "0.02"},
        "lines": [
            {
                "value": "0.6",
                "points": [
                    {
                        "x": 0.04,
                        "configuration_index": 1,
                        "simulations": 10,
                        "successes": 8,
                        "success_rate": 0.8,
                    },
                    {
                        "x": 0.05,
                        "configuration_index": 0,
                        "simulations": 10,
                        "successes": 4,
                        "success_rate": 0.4,
                    },
                ],
            },
            {
                "value": "0.8",
                "points": [
                    {
                        "x": 0.04,
                        "configuration_index": 3,
                        "simulations": 10,
                        "successes": 7,
                        "success_rate": 0.7,
                    },
                    {
                        "x": 0.05,
                        "configuration_index": 2,
                        "simulations": 10,
                        "successes": 3,
                        "success_rate": 0.3,
                    },
                ],
            },
        ],
    }
    assert [request.path for request in service.requests] == [
        f"/runs/{UUID}/results"
    ]
