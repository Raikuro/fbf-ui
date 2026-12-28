"""API routes for SWR optimization jobs, results, and wealth distributions."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status
from fbf.core import CoreError
from pydantic import BaseModel

from fbf.ui.api import errors
from fbf.ui.orchestration.execution_service import ExecutionStatus
from fbf.ui.orchestration.optimization_service import (
    OptimizationService,
    OptimizationStateDTO,
    SwrCurvePointDTO,
    SwrCurveRequest,
    SwrCurveResultDTO,
)
from fbf.ui.visualization import (
    ChartSpecDTO,
    ResultVisualizationTransformer,
)
from fbf.ui.visualization.models import TerminalWealthPercentilesDTO

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/optimize", tags=["optimize"])
_service = OptimizationService()
_transformer = ResultVisualizationTransformer()
_DEFAULT_STUDY_SERVICE = errors._study_service
_study_service = errors._study_service

_INVALID_STUDY_MESSAGE = (
    "The optimization study could not be built from the supplied "
    "configuration and dataset."
)
_TERMINAL_STATES: frozenset[ExecutionStatus] = frozenset(
    {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    }
)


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


def _not_found(job_id: str) -> Exception:
    return errors.http_error(
        status.HTTP_404_NOT_FOUND,
        "JOB_NOT_FOUND",
        f"Job {job_id!r} not found.",
    )


def _resolve_data_dir(data_dir: str | None) -> str:
    service = (
        _study_service
        if _study_service is not _DEFAULT_STUDY_SERVICE
        else errors._study_service
    )
    return errors.resolve_data_dir(data_dir, study_service=service)


def _invalid_study() -> Exception:
    return errors.http_error(
        status.HTTP_400_BAD_REQUEST,
        "INVALID_STUDY",
        _INVALID_STUDY_MESSAGE,
    )


@router.post(
    "",
    response_model=OptimizationStateDTO,
    status_code=status.HTTP_201_CREATED,
)
def start_optimization(payload: SwrCurveRequest) -> OptimizationStateDTO:
    """Validate parameters and queue an SWR optimization job."""
    data_dir = _resolve_data_dir(payload.data_dir)
    try:
        return _service.submit(payload, data_dir)
    except (OSError, ValueError, CoreError):
        raise _invalid_study() from None
    except Exception:
        logger.exception("Unexpected error building an SWR optimization study")
        raise _invalid_study() from None


@router.get("/{job_id}", response_model=OptimizationStateDTO)
def get_optimization(job_id: str) -> OptimizationStateDTO:
    """Return the current state of an optimization job."""
    state = _service.get_state(job_id)
    if state is None:
        raise _not_found(job_id)
    return state


@router.post("/{job_id}/cancel", response_model=OptimizationStateDTO)
def cancel_optimization(job_id: str) -> OptimizationStateDTO:
    """Request cancellation of a queued or running optimization job."""
    existing = _service.get_state(job_id)
    if existing is None:
        raise _not_found(job_id)
    if existing.status in _TERMINAL_STATES:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "INVALID_STATE",
            f"Job is already in terminal state {existing.status.value!r}.",
        )
    state = _service.request_cancel(job_id)
    if state is None:
        raise _not_found(job_id)
    return state


@router.get("/{job_id}/result", response_model=SwrResultResponse)
def get_optimization_result(job_id: str) -> SwrResultResponse:
    """Return the completed SWR curve result and comparison chart."""
    state = _service.get_state(job_id)
    if state is None:
        raise _not_found(job_id)
    if state.status != ExecutionStatus.COMPLETED:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Job {job_id!r} result is not ready.",
        )
    result = _service.get_result(job_id)
    if result is None:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Job {job_id!r} result is not ready.",
        )
    return SwrResultResponse(
        result=result,
        chart=_transformer.build_swr_comparison_chart(result),
    )


def _matching_point(
    result: SwrCurveResultDTO, withdrawal_rate: float
) -> SwrCurvePointDTO | None:
    for point in result.points:
        if point.withdrawal_rate == withdrawal_rate:
            return point
    return None


@router.get("/{job_id}/distribution", response_model=WealthDistributionResponse)
def get_optimization_distribution(
    job_id: str,
    withdrawal_rate: Annotated[float, Query(allow_inf_nan=False)],
) -> WealthDistributionResponse:
    """Return terminal wealth distribution data for a grid withdrawal rate."""
    state = _service.get_state(job_id)
    if state is None:
        raise _not_found(job_id)
    if state.status != ExecutionStatus.COMPLETED:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Job {job_id!r} result is not ready.",
        )
    result = _service.get_result(job_id)
    if result is None:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Job {job_id!r} result is not ready.",
        )
    point = _matching_point(result, withdrawal_rate)
    if point is None:
        raise errors.http_error(
            status.HTTP_400_BAD_REQUEST,
            "RATE_NOT_IN_GRID",
            "The requested withdrawal rate is not a point in the result grid.",
        )
    decimal_rate = Decimal(str(point.withdrawal_rate))
    wealth = _service.get_terminal_wealth(job_id, decimal_rate)
    if wealth is None:
        raise errors.http_error(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Job {job_id!r} distribution is not ready.",
        )
    return WealthDistributionResponse(
        withdrawal_rate=point.withdrawal_rate,
        total_cohorts=point.total_cohorts,
        depletion_probability=1.0 - point.depletion_success_rate,
        preservation_probability=point.preservation_success_rate,
        percentiles=_transformer.terminal_wealth_percentiles(wealth),
        chart=_transformer.build_terminal_wealth_histogram(
            wealth, result.initial_wealth
        ),
    )
