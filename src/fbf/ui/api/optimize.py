"""API routes for SWR optimization runs, results, and wealth distributions."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from pydantic import BaseModel

from fbf.ui.api.dependencies import Client
from fbf.ui.orchestration import optimization_service
from fbf.ui.orchestration.optimization_service import (
    SwrCurveRequest,
    SwrCurveResultDTO,
)
from fbf.ui.orchestration.run_service import RunDTO
from fbf.ui.visualization import ChartSpecDTO, ResultVisualizationTransformer
from fbf.ui.visualization.models import TerminalWealthPercentilesDTO

router = APIRouter(prefix="/optimize", tags=["optimize"])
_transformer = ResultVisualizationTransformer()


class SwrResultResponse(BaseModel):
    """Completed SWR result paired with its comparison chart specification."""

    result: SwrCurveResultDTO
    chart: ChartSpecDTO


class WealthDistributionResponse(BaseModel):
    """Terminal wealth distribution metadata for one withdrawal rate."""

    withdrawal_rate: float
    total_cohorts: int
    depletion_probability: float
    preservation_probability: float
    percentiles: TerminalWealthPercentilesDTO
    chart: ChartSpecDTO


@router.post("", response_model=RunDTO, status_code=status.HTTP_201_CREATED)
def start_optimization(payload: SwrCurveRequest, client: Client) -> RunDTO:
    """Submit a standard SWR search study to the service."""
    return optimization_service.submit_search(client, payload)


@router.get("/{run_id}/result", response_model=SwrResultResponse)
def get_optimization_result(
    run_id: UUID,
    client: Client,
    target_success_rate: Annotated[
        Decimal,
        Query(gt=0, le=1, max_digits=7, decimal_places=6),
    ] = Decimal("0.95"),
) -> SwrResultResponse:
    """Return the completed SWR curve result and comparison chart."""
    result, run = optimization_service.get_result(
        client, run_id, target_success_rate
    )
    return SwrResultResponse(
        result=result,
        chart=_transformer.build_swr_comparison_chart(result, run),
    )


@router.get("/{run_id}/distribution", response_model=WealthDistributionResponse)
def get_optimization_distribution(
    run_id: UUID,
    client: Client,
    withdrawal_rate: Annotated[Decimal, Query(allow_inf_nan=False)],
) -> WealthDistributionResponse:
    """Return terminal wealth distribution data for a grid withdrawal rate."""
    point, wealth, run = optimization_service.get_distribution(
        client, run_id, withdrawal_rate
    )
    return WealthDistributionResponse(
        withdrawal_rate=point.withdrawal_rate,
        total_cohorts=point.total_cohorts,
        depletion_probability=1.0 - point.depletion_success_rate,
        preservation_probability=point.preservation_success_rate,
        percentiles=_transformer.terminal_wealth_percentiles(wealth),
        chart=_transformer.build_terminal_wealth_histogram(wealth, run),
    )
