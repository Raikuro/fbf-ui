"""API routes for runs served by fbf-api."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from fbf.ui.api.dependencies import Client
from fbf.ui.orchestration import run_service
from fbf.ui.orchestration.export_service import open_package
from fbf.ui.orchestration.run_service import (
    CohortGridDTO,
    ResultsDTO,
    ResultStatisticsDTO,
    RunDTO,
    RunPageDTO,
    RunState,
    TrajectoryDTO,
)
from fbf.ui.orchestration.study_service import StudyConfigDTO

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=RunDTO, status_code=status.HTTP_201_CREATED)
def create_run(config: StudyConfigDTO, client: Client) -> RunDTO:
    """Submit a study to the service."""
    return run_service.create_run(client, config)


@router.get("", response_model=RunPageDTO)
def list_runs(
    client: Client,
    state: RunState | None = None,
    before: UUID | None = None,
) -> RunPageDTO:
    """List one page of runs."""
    return run_service.list_runs(
        client, state=state, before=None if before is None else str(before)
    )


@router.get("/{uuid}", response_model=RunDTO)
def get_run(uuid: UUID, client: Client) -> RunDTO:
    """Return one run."""
    return run_service.get_run(client, uuid)


@router.get("/{uuid}/package")
def export_run_package(uuid: UUID, client: Client) -> StreamingResponse:
    """Download the reproducible package of a completed run."""
    return StreamingResponse(
        open_package(client, uuid),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="run-{uuid}.zip"'},
    )


@router.post("/{uuid}/cancel", response_model=RunDTO)
def cancel_run(uuid: UUID, client: Client) -> RunDTO:
    """Cancel one run."""
    return run_service.cancel_run(client, uuid)


@router.delete("/{uuid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(uuid: UUID, client: Client) -> Response:
    """Delete one run and its results."""
    run_service.delete_run(client, uuid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{uuid}/pause", response_model=RunDTO)
def pause_run(uuid: UUID, client: Client) -> RunDTO:
    """Pause one run."""
    return run_service.pause_run(client, uuid)


@router.post("/{uuid}/resume", response_model=RunDTO)
def resume_run(uuid: UUID, client: Client) -> RunDTO:
    """Resume one run."""
    return run_service.resume_run(client, uuid)


@router.get("/{uuid}/results", response_model=ResultsDTO)
def get_results(
    uuid: UUID,
    client: Client,
    start: Annotated[list[str] | None, Query()] = None,
) -> ResultsDTO:
    """Return the results summary of a run, optionally of cohorts by market state."""
    return run_service.get_results(client, uuid, start or [])


@router.get(
    "/{uuid}/configurations/{index}/statistics",
    response_model=ResultStatisticsDTO,
)
def get_statistics(uuid: UUID, index: int, client: Client) -> ResultStatisticsDTO:
    """Return aggregated statistics for one configuration."""
    return run_service.get_statistics(client, uuid, index)


@router.get(
    "/{uuid}/configurations/{index}/cohort-grid",
    response_model=CohortGridDTO,
)
def get_cohort_grid(uuid: UUID, index: int, client: Client) -> CohortGridDTO:
    """Return the cohort × horizon grid for one configuration."""
    return run_service.get_cohort_grid(client, uuid, index)


@router.get(
    "/{uuid}/configurations/{index}/trajectories/{cohort_index}",
    response_model=TrajectoryDTO,
)
def get_trajectory(
    uuid: UUID, index: int, cohort_index: int, client: Client
) -> TrajectoryDTO:
    """Return the trajectory of one cohort."""
    return run_service.get_trajectory(client, uuid, index, cohort_index)
