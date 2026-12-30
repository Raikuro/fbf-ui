"""P10 Stage 4 tests: results dashboard route, navigation, and API integration."""

from __future__ import annotations

from uuid import UUID

from fastapi.testclient import TestClient
from support import FakeService

RUN_ID = "11111111-1111-4111-8111-111111111111"


def _configuration(**changes: object) -> dict[str, object]:
    return {
        "configuration_index": 0,
        "parameters": {
            "equity_allocation": "0.6",
            "withdrawal_rate": "0.04",
            "horizon_years": 30,
        },
        "simulations": 3,
        "successes": 3,
        "lowest_final_wealth": "500000",
        "median_final_wealth": "501000",
        "highest_final_wealth": "502000",
        "mean_final_wealth": "501000",
        "worst_drawdown": 0.35,
        "mean_max_drawdown": 0.2,
        "currency": "EUR",
    } | changes


def _results(**changes: object) -> dict[str, object]:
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
        "final_wealth": "500000.00",
        "max_drawdown": 0.05,
        "months_simulated": 361,
    } | changes


def _trajectory() -> dict[str, object]:
    return {
        "configuration_index": 0,
        "first_cohort": 0,
        "cohorts": [
            {
                "cohort_index": 0,
                "cohort_date": "2000-01-01",
                "outcome": _outcome(),
                "months": [
                    {"date": "2000-01-01", "wealth": "500000.00"},
                    {"date": "2000-02-01", "wealth": "501000.00"},
                ],
            }
        ],
    }


# ===========================================================================
# 1. Results presentation route
# ===========================================================================


class TestResultDetailRoute:
    def test_html_contains_result_id(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert RUN_ID in response.text

    def test_html_contains_chart_canvases(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert 'id="wealth-chart"' in response.text
        assert 'id="failure-chart"' in response.text
        assert 'id="trajectory-chart"' in response.text

    def test_html_includes_chartjs(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "chart.js" in response.text.lower() or "chart.umd" in response.text.lower()

    def test_html_contains_summary_card(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert 'id="summary-card"' in response.text

    def test_html_contains_breadcrumb(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "breadcrumb" in response.text


# ===========================================================================
# 2. API integration (against the fake service)
# ===========================================================================


class TestAPIIntegration:
    def test_summary_endpoint_with_real_data(
        self, client: TestClient, service: FakeService
    ) -> None:
        service.answer("GET", f"/runs/{RUN_ID}/results", _results())
        response = client.get(f"/api/v1/runs/{RUN_ID}/results")
        assert response.status_code == 200
        data = response.json()
        assert data["complete"] is True
        assert data["currency"] == "EUR"
        assert data["configurations"][0]["simulations"] == 3
        assert data["configurations"][0]["successes"] == 3

    def test_statistics_endpoint_with_real_data(
        self, client: TestClient, service: FakeService
    ) -> None:
        service.answer("GET", f"/runs/{RUN_ID}/results", _results())
        service.answer(
            "GET",
            f"/runs/{RUN_ID}/outcomes",
            {
                "complete": True,
                "outcomes": [
                    _outcome(
                        success=True,
                        final_wealth="500000.00",
                    ),
                    _outcome(
                        success=False,
                        final_wealth="0.00",
                        failure_month=12,
                        failure_state="depleted",
                    ),
                ],
                "next": None,
            },
        )
        response = client.get(
            f"/api/v1/runs/{RUN_ID}/configurations/0/statistics"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total_units"] == 2
        assert "terminal_wealth" in data
        assert "failure_months" in data
        assert "max_drawdown" in data
        assert data["failure_months"]["histogram"] == [{"month": 12, "count": 1}]

    def test_trajectory_endpoint_with_real_data(
        self, client: TestClient, service: FakeService
    ) -> None:
        service.answer("GET", f"/runs/{RUN_ID}/trajectories", _trajectory())
        response = client.get(
            f"/api/v1/runs/{RUN_ID}/configurations/0/trajectories/0"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["cohort_date"] == "2000-01-01"
        assert data["months"][0] == {"date": "2000-01-01", "wealth": 500000.0}


# ===========================================================================
# 3. Missing/empty/error behavior
# ===========================================================================


class TestMissingEmptyErrorBehavior:
    def test_results_page_renders_for_any_id(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "error-card" in response.text

    def test_invalid_uuid_in_results_route_is_422(self, client: TestClient) -> None:
        response = client.get("/results/completely-invalid-id")
        assert response.status_code == 422


def test_run_id_is_a_uuid() -> None:
    UUID(RUN_ID)
