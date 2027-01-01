"""P11 Stage 5 tests: cohort heatmap frontend integration."""

from __future__ import annotations

from fastapi.testclient import TestClient
from support import FakeService

RUN_ID = "11111111-1111-4111-8111-111111111111"


def _configuration(index: int = 0, **changes: object) -> dict[str, object]:
    return {
        "configuration_index": index,
        "parameters": {
            "equity_allocation": "0.5",
            "withdrawal_rate": "0.04",
            "horizon_years": 30,
        },
        "simulations": 1,
        "successes": 1,
        "lowest_final_wealth": "500000",
        "median_final_wealth": "500000",
        "highest_final_wealth": "500000",
        "mean_final_wealth": "500000",
        "worst_drawdown": 0.05,
        "mean_max_drawdown": 0.05,
        "currency": "EUR",
    } | changes


def _outcome(**changes: object) -> dict[str, object]:
    return {
        "configuration_index": 0,
        "cohort_index": 0,
        "cohort_date": "2000-01-01",
        "success": True,
        "failure_month": None,
        "failure_state": None,
        "final_wealth": "500000",
        "max_drawdown": 0.05,
        "months_simulated": 361,
    } | changes


# ===========================================================================
# 1. Template Rendering
# ===========================================================================


class TestTemplateRendering:
    def test_cohort_heatmap_card_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "cohort-heatmap-card" in response.text

    def test_parameter_selector_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "p11-param-select" in response.text

    def test_heatmap_canvas_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "cohort-heatmap-chart" in response.text

    def test_chartjs_matrix_dependency_loaded(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "chartjs-chart-matrix" in response.text

    def test_p11_loading_element_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "p11-loading" in response.text

    def test_p11_empty_element_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "p11-empty" in response.text

    def test_p11_error_element_present(self, client: TestClient) -> None:
        response = client.get(f"/results/{RUN_ID}")
        assert response.status_code == 200
        assert "p11-error" in response.text


# ===========================================================================
# 2. API Integration
# ===========================================================================


class TestAPIIntegration:
    def test_parameters_endpoint_accessible(
        self, client: TestClient, service: FakeService
    ) -> None:
        service.answer(
            "GET",
            f"/runs/{RUN_ID}/results",
            {
                "complete": True,
                "cohorts": 2,
                "configurations": [_configuration(index) for index in range(4)],
            },
        )
        response = client.get(f"/api/v1/runs/{RUN_ID}/results")
        assert response.status_code == 200
        data = response.json()
        assert len(data["configurations"]) == 4

    def test_cohort_grid_endpoint_accessible(
        self, client: TestClient, service: FakeService
    ) -> None:
        service.answer(
            "GET",
            f"/runs/{RUN_ID}/results",
            {"complete": True, "cohorts": 2, "configurations": [_configuration()]},
        )
        service.answer(
            "GET",
            f"/runs/{RUN_ID}/outcomes",
            {"complete": True, "outcomes": [_outcome()], "next": None},
        )
        response = client.get(
            f"/api/v1/runs/{RUN_ID}/configurations/0/cohort-grid"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["cohorts"] == ["2000-01-01"]
        assert data["horizons"] == [30]
        assert "grid" in data
