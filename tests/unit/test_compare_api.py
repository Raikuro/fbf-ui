"""API tests for configuration comparisons."""

from __future__ import annotations

from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from support import UUID, FakeService, run_answer

OTHER_UUID = "22222222-2222-4222-8222-222222222222"
LETTERS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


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
    return {
        "complete": True,
        "cohorts": configurations[0]["simulations"],
        "configurations": configurations,
    }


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


def _install_completed_runs(
    service: FakeService, runs: list[dict[str, Any]], results: dict[str, dict[str, Any]]
) -> None:
    for run in runs:
        uuid = run["uuid"]
        service.answer("GET", f"/runs/{uuid}", run)
        service.answer("GET", f"/runs/{uuid}/results", results[uuid])


def _error(response: Any) -> dict[str, Any]:
    return cast(dict[str, Any], response.json()["detail"]["error"])


def test_two_runs_compare_numeric_parameters_and_missing_and_bool(
    client: TestClient, service: FakeService
) -> None:
    one = run_answer(uuid=UUID, state="completed", study_name="One")
    two = run_answer(uuid=OTHER_UUID, state="completed", study_name="Two")
    _install_completed_runs(
        service,
        [one, two],
        {
            UUID: _results([
                _configuration(0, {"rate": "0.6", "months": 30, "flag": True, "bit": True}),
            ]),
            OTHER_UUID: _results([
                _configuration(0, {"rate": "0.60", "months": "30", "bit": 1, "only_other": "x"}),
            ]),
        },
    )
    definition = {"config": {}, "initial_wealth": {"amount": "1000000"}}
    service.answer("GET", f"/runs/{UUID}/definition", definition)
    service.answer("GET", f"/runs/{OTHER_UUID}/definition", definition)
    response = client.get(
        "/api/v1/compare",
        params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")],
    )
    assert response.status_code == 200
    assert response.json()["different_parameters"] == [
        {"name": "flag", "values": [True, None]},
        {"name": "bit", "values": [True, 1]},
        {"name": "only_other", "values": [None, "x"]},
    ]


def _definition(wealth: str = "1000000", **config: Any) -> dict[str, Any]:
    return {"config": config, "initial_wealth": {"amount": wealth, "currency": "EUR"}}


@pytest.mark.parametrize(
    ("run", "definition", "code"),
    [
        ({"data_hash": "f" * 64}, _definition(expense_ratio="0.01"), "data"),
        ({"core_version": "2.0"}, _definition(expense_ratio="0.01"), "core_version"),
        ({}, _definition("2000000", expense_ratio="0.01"), "initial_wealth"),
        ({}, _definition(expense_ratio="0.02"), "settings"),
        (
            {},
            _definition(expense_ratio="0.01", loans=[], debt_ltv_is_failure=False),
            "settings",
        ),
    ],
)
def test_each_difference_has_its_warning(
    client: TestClient,
    service: FakeService,
    run: dict[str, Any],
    definition: dict[str, Any],
    code: str,
) -> None:
    results = _results([_configuration(0, {})])
    _install_completed_runs(
        service,
        [run_answer(state="completed"), run_answer(uuid=OTHER_UUID, state="completed") | run],
        {UUID: results, OTHER_UUID: results},
    )
    service.answer("GET", f"/runs/{UUID}/definition", _definition(expense_ratio="0.01"))
    service.answer("GET", f"/runs/{OTHER_UUID}/definition", definition)
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")])
    assert [warning["code"] for warning in response.json()["warnings"]] == [code]


def test_warning_exclusions_and_initial_wealth_decimal_equivalence(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer("GET", f"/runs/{OTHER_UUID}", run_answer(uuid=OTHER_UUID, state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results([_configuration(0, {})]))
    service.answer("GET", f"/runs/{OTHER_UUID}/results", _results([_configuration(0, {})]))
    base_config = {
        "name": "A", "horizon_years": 30, "cohort_start_date": "1960-01-01",
        "withdrawal_policy_values": [0.04],
        "description": "ignored", "expense_ratio": "0.01", "debt_ltv_limit": "0.5",
    }
    service.answer("GET", f"/runs/{UUID}/definition", {
        "config": base_config,
        "initial_wealth": {"amount": "1000000"},
    })
    service.answer("GET", f"/runs/{OTHER_UUID}/definition", {
        "config": base_config | {"name": "B", "horizon_years": 60,
                                 "cohort_start_date": "1970-01-01",
                                 "withdrawal_policy_values": [0.05],
                                 "debt_ltv_limit": "0.6"},
        "initial_wealth": {"amount": "1000000.00"},
    })
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")])
    assert response.status_code == 200
    assert response.json()["warnings"] == []


def test_missing_definition_key_with_value_is_settings(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer("GET", f"/runs/{OTHER_UUID}", run_answer(uuid=OTHER_UUID, state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results([_configuration(0, {})]))
    service.answer("GET", f"/runs/{OTHER_UUID}/results", _results([_configuration(0, {})]))
    service.answer(
        "GET", f"/runs/{UUID}/definition",
        {"config": {}, "initial_wealth": {"amount": "1000000"}},
    )
    service.answer(
        "GET", f"/runs/{OTHER_UUID}/definition",
        {"config": {"expense_ratio": "0.01"},
         "initial_wealth": {"amount": "1000000"}},
    )
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")])
    assert response.status_code == 200
    assert response.json()["warnings"] == [{
        "code": "settings",
        "message": "The runs use different settings: expense_ratio.",
    }]


def test_a_definition_without_optional_settings_has_their_defaults(
    client: TestClient, service: FakeService
) -> None:
    results = _results([_configuration(0, {})])
    _install_completed_runs(
        service,
        [run_answer(state="completed"), run_answer(uuid=OTHER_UUID, state="completed")],
        {UUID: results, OTHER_UUID: results},
    )
    service.answer("GET", f"/runs/{UUID}/definition", _definition())
    service.answer(
        "GET",
        f"/runs/{OTHER_UUID}/definition",
        _definition(loans=[{"amount": "0.5"}], debt_ltv_is_failure=True),
    )

    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")])

    assert [warning["message"] for warning in response.json()["warnings"]] == [
        "The runs use different settings: loans."
    ]


def test_different_currencies_is_400(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer("GET", f"/runs/{OTHER_UUID}", run_answer(uuid=OTHER_UUID, state="completed"))
    service.answer(
        "GET", f"/runs/{UUID}/results",
        _results([_configuration(0, {}) | {"currency": "EUR"}]),
    )
    service.answer(
        "GET", f"/runs/{OTHER_UUID}/results",
        _results([_configuration(0, {}) | {"currency": "USD"}]),
    )
    definition = {"config": {}, "initial_wealth": {"amount": "1000000"}}
    service.answer("GET", f"/runs/{UUID}/definition", definition)
    service.answer("GET", f"/runs/{OTHER_UUID}/definition", definition)
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0")])
    assert response.status_code == 400
    assert _error(response)["code"] == "DIFFERENT_CURRENCIES"
    assert "EUR" in _error(response)["message"]
    assert "USD" in _error(response)["message"]


@pytest.mark.parametrize("selection", [
    None, ["bad"], ["bad:0"], [f"{UUID}:0", f"{UUID}:0"],
    [f"{LETTERS}:0", f"{LETTERS.upper()}:0"], ["not-a-uuid:0"],
    [f"{UUID}:-1"], [f"{UUID}:1.5"], [f"{UUID}:" + ("9" * 30)],
    [f"{UUID}:0", f"{UUID}:1", f"{UUID}:2", f"{UUID}:3", f"{UUID}:4", f"{UUID}:5", f"{UUID}:6"],
    [f"{UUID}:{"x" * 1000}"],
])
def test_invalid_selections_make_no_service_request(
    client: TestClient, service: FakeService, selection: list[str] | None
) -> None:
    params: Any = [] if selection is None else [("c", value) for value in selection]
    response = client.get("/api/v1/compare", params=params)
    assert response.status_code == 400
    error = _error(response)
    assert error["code"] == "INVALID_SELECTION"
    assert len(error["message"]) < 200
    assert service.requests == []


@pytest.mark.parametrize("route", [
    "/api/v1/compare",
    "/api/v1/compare/start-months",
    "/api/v1/compare/curve",
])
def test_not_completed_run_in_three_routes(
    client: TestClient, service: FakeService, route: str
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="running"))
    service.answer("GET", f"/runs/{UUID}/results", {
        "complete": False, "cohorts": 0, "configurations": []
    })
    params: Any
    if "curve" in route:
        params = {"run": UUID, "index": 0}
    else:
        params = (
            [("c", f"{UUID}:0"), ("c", f"{UUID}:1")]
            if "start-months" in route
            else [("c", f"{UUID}:0")]
        )
    response = client.get(route, params=params)
    assert response.status_code == 409
    assert _error(response)["code"] == "RESULT_NOT_READY"


def test_six_selections_accepted_but_curve_index_is_not_selection(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results([
        _configuration(index, {}) for index in range(6)
    ]))
    values: Any = [("c", f"{UUID}:{index}") for index in range(6)]
    response = client.get("/api/v1/compare", params=values)
    assert response.status_code == 200
    assert len(response.json()["configurations"]) == 6

    curve = client.get("/api/v1/compare/curve", params={"run": UUID, "index": "1.5"})
    assert curve.status_code == 422


def test_missing_configuration_is_404(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer("GET", f"/runs/{UUID}/results", _results([_configuration(0, {})]))
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:30")])
    assert response.status_code == 404
    assert _error(response)["code"] == "CONFIGURATION_NOT_FOUND"


def test_run_not_known_is_service_status_and_message(
    client: TestClient, service: FakeService
) -> None:
    service.refuse("GET", f"/runs/{OTHER_UUID}", 404, "Run not found")
    response = client.get("/api/v1/compare", params=[("c", f"{OTHER_UUID}:0")])
    assert response.status_code == 404
    assert _error(response)["code"] == "some_code"
    assert _error(response)["message"] == "Run not found"


def test_start_months_exact_common_indexes_dates_and_pairs(
    client: TestClient, service: FakeService
) -> None:
    runs = [run_answer(uuid=UUID, state="completed"),
            run_answer(uuid=OTHER_UUID, state="completed")]
    for run in runs:
        service.answer("GET", f"/runs/{run['uuid']}", run)
    service.answer_query("GET", f"/runs/{UUID}/outcomes",
        {"configuration_index": "0", "limit": "10000"},
        {"complete": True, "outcomes": [
            _outcome(0, "1966-01", False, 5),
            _outcome(0, "1967-02", False, 7),
            _outcome(0, "1968-03", True, 9),
        ], "next": None})
    service.answer_query("GET", f"/runs/{OTHER_UUID}/outcomes",
        {"configuration_index": "0", "limit": "10000"},
        {"complete": True, "outcomes": [
            _outcome(0, "1966-01", True, 2),
            _outcome(0, "1967-02", True, 3) | {"cohort_date": "1967-02-28"},
            _outcome(0, "1969-04", True, 11),
        ], "next": None})
    response = client.get("/api/v1/compare/start-months", params=[
        ("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0"),
    ])
    assert response.status_code == 200
    assert response.json()["start_months"] == [
        {"month": "1966-01", "cohort_indexes": [5, 2]},
        {"month": "1967-02", "cohort_indexes": [7, 3]},
    ]
    assert response.json()["pairs"] == [
        {"failing": 0, "surviving": 1, "common": 2,
         "start_months": ["1966-01", "1967-02"]},
        {"failing": 1, "surviving": 0, "common": 2, "start_months": []},
    ]
    assert response.json()["warnings"] == [{
        "code": "start_months",
        "message": (
            "The configurations do not have the same start months; "
            "only common ones are compared."
        ),
    }]


def test_start_months_common_by_pair_when_third_has_fewer(
    client: TestClient, service: FakeService
) -> None:
    third = "33333333-3333-4333-8333-333333333333"
    for uuid in (UUID, OTHER_UUID, third):
        service.answer("GET", f"/runs/{uuid}", run_answer(uuid=uuid, state="completed"))
    for uuid, months in ((UUID, ["1966-01", "1967-02", "1968-03"]),
                         (OTHER_UUID, ["1966-01", "1967-02"]),
                         (third, ["1966-01", "1967-02", "1968-03"])):
        service.answer_query("GET", f"/runs/{uuid}/outcomes",
            {"configuration_index": "0", "limit": "10000"},
            {"complete": True, "outcomes": [
                _outcome(0, month, True, index) for index, month in enumerate(months)
            ], "next": None})
    response = client.get("/api/v1/compare/start-months", params=[
        ("c", f"{UUID}:0"), ("c", f"{OTHER_UUID}:0"), ("c", f"{third}:0"),
    ])
    assert response.status_code == 200
    assert [item["month"] for item in response.json()["start_months"]] == [
        "1966-01", "1967-02",
    ]
    assert [
        (pair["failing"], pair["surviving"], pair["common"]) for pair in response.json()["pairs"]
    ] == [(0, 1, 2), (0, 2, 3), (1, 0, 2), (1, 2, 2), (2, 0, 3), (2, 1, 2)]


def test_start_months_requests_one_outcome_page_per_selection(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    for index in (0, 1):
        service.answer_query("GET", f"/runs/{UUID}/outcomes",
            {"configuration_index": str(index), "limit": "10000"},
            {"complete": True, "outcomes": [_outcome(index, "1966-01", True, 0)], "next": None})
    response = client.get("/api/v1/compare/start-months", params=[
        ("c", f"{UUID}:0"), ("c", f"{UUID}:1"),
    ])
    assert response.status_code == 200
    outcome_requests = [
        request for request in service.requests
        if request.path.endswith("/outcomes")
    ]
    assert [request.query["configuration_index"] for request in outcome_requests] == ["0", "1"]
    assert [request.path for request in service.requests].count(f"/runs/{UUID}") == 1
    assert response.json()["warnings"] == []


def test_curve_variations_missing_line_bool_text_and_order(
    client: TestClient, service: FakeService
) -> None:
    configurations = [
        _configuration(0, {"x": "0.05", "line": "0.6", "bool": True, "text": "A"}),
        _configuration(1, {"x": "0.04", "line": "0.6", "bool": True, "text": "A"}),
        _configuration(2, {"x": "0.05", "line": "0.8", "bool": True, "text": "B"}),
        _configuration(3, {"x": "0.04", "line": "0.8", "bool": True, "text": "B"}),
    ]
    service.answer("GET", f"/runs/{UUID}/results", _results(configurations))
    response = client.get("/api/v1/compare/curve",
                          params={"run": UUID, "index": 0, "x": "x", "line": "line"})
    assert response.status_code == 200
    answer = response.json()
    assert answer["fixed"] == {"text": "A"}
    assert answer["lines"][0]["value"] == "0.6"
    assert [point["x"] for point in answer["lines"][0]["points"]] == [0.04, 0.05]
    assert answer["x_parameters"] == ["x", "line"]
    assert "text" in answer["line_parameters"]
    assert "bool" not in answer["line_parameters"]


@pytest.mark.parametrize(("params", "code"), [
    ({"run": UUID, "index": 0, "x": "bad"}, "INVALID_PARAMETERS"),
    ({"run": UUID, "index": 0, "line": "bad"}, "INVALID_PARAMETERS"),
    ({"run": UUID, "index": 0, "x": "x", "line": "x"}, "INVALID_PARAMETERS"),
])
def test_curve_bad_parameters(
    client: TestClient, service: FakeService, params: dict[str, Any], code: str
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results([
        _configuration(0, {"x": "0.04"}),
        _configuration(1, {"x": "0.05"}),
    ]))
    response = client.get("/api/v1/compare/curve", params=params)
    assert response.status_code == 400
    assert _error(response)["code"] == code


def test_curve_no_numeric_parameter_and_line_missing_values(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results([
        _configuration(0, {"text": "A"}),
        _configuration(1, {"text": "B"}),
    ]))
    response = client.get("/api/v1/compare/curve", params={"run": UUID, "index": 0})
    assert response.status_code == 200
    assert response.json()["x"] is None
    assert response.json()["lines"] == []
    assert response.json()["x_parameters"] == []

    service.answers[("GET", f"/runs/{UUID}/results")] = [(200, _results([
        _configuration(0, {"x": "0.04", "line": "A"}),
        _configuration(1, {"x": "0.05"}),
    ]))]
    response = client.get("/api/v1/compare/curve",
                          params={"run": UUID, "index": 0, "x": "x", "line": "line"})
    assert response.status_code == 200
    lines = response.json()["lines"]
    assert [(line["value"], [point["x"] for point in line["points"]]) for line in lines] == [
        ("A", [0.04]),
        (None, [0.05]),
    ]


def test_curve_default_parameters_and_no_lines(client: TestClient, service: FakeService) -> None:
    service.answer("GET", f"/runs/{UUID}/results", _results([
        _configuration(0, {"text": "A", "horizon_years": 60, "rate": "0.04"}),
        _configuration(1, {"text": "A", "horizon_years": 30, "rate": "0.04"}),
        _configuration(2, {"text": "B", "horizon_years": 30, "rate": "0.05"}),
    ]))
    path = "/api/v1/compare/curve"
    answer = client.get(path, params={"run": UUID, "index": 0}).json()
    assert (answer["x"], answer["line"]) == ("horizon_years", "text")
    answer = client.get(path, params={"run": UUID, "index": 0, "line": ""}).json()
    assert (answer["x"], answer["line"]) == ("horizon_years", None)
    assert answer["fixed"] == {"text": "A", "rate": "0.04"}
    [line] = answer["lines"]
    assert line["value"] is None
    assert [point["x"] for point in line["points"]] == [30, 60]


def test_start_months_need_two_configurations(client: TestClient, service: FakeService) -> None:
    response = client.get("/api/v1/compare/start-months", params=[("c", f"{UUID}:0")])
    assert response.status_code == 400
    assert _error(response)["code"] == "INVALID_SELECTION"
    assert service.requests == []


def test_service_that_does_not_answer(client: TestClient, service: FakeService) -> None:
    service.server_close()
    response = client.get("/api/v1/compare", params=[("c", f"{UUID}:0")])
    assert response.status_code == 503
    assert _error(response)["code"] == "service_unavailable"


def test_start_month_outcomes_missing_is_404(
    client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(uuid=UUID, state="completed"))
    service.answer_query("GET", f"/runs/{UUID}/outcomes",
        {"configuration_index": "0", "limit": "10000"},
        {"complete": True, "outcomes": [], "next": None})
    response = client.get("/api/v1/compare/start-months", params=[
        ("c", f"{UUID}:0"), ("c", f"{UUID}:1"),
    ])
    assert response.status_code == 404
    assert _error(response)["code"] == "CONFIGURATION_NOT_FOUND"
