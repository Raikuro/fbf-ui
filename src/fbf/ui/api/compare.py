"""Read-only API routes for comparing configurations."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from fbf.ui.api.dependencies import Client
from fbf.ui.orchestration import compare_service
from fbf.ui.orchestration.compare_service import (
    ComparisonDTO,
    StartMonthsDTO,
    SuccessCurveDTO,
)

router = APIRouter(prefix="/compare", tags=["compare"])


@router.get("", response_model=ComparisonDTO)
def compare_configurations(
    client: Client, c: Annotated[list[str] | None, Query()] = None
) -> ComparisonDTO:
    """Compare selected configurations."""
    return compare_service.compare(client, c)


@router.get("/start-months", response_model=StartMonthsDTO)
def compare_start_months(
    client: Client, c: Annotated[list[str] | None, Query()] = None
) -> StartMonthsDTO:
    """Compare start months and pairwise failures."""
    return compare_service.compare_start_months(client, c)


@router.get("/curve", response_model=SuccessCurveDTO)
def success_curve(
    client: Client,
    run: UUID,
    index: Annotated[int, Query(ge=0)],
    x: str | None = None,
    line: str | None = None,
) -> SuccessCurveDTO:
    """Build a success curve from a run's results."""
    return compare_service.success_curve(client, run, index, x, line)
