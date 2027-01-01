"""Health check API router for fbf-ui."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from fbf.ui import __version__ as ui_version
from fbf.ui.api.dependencies import Client
from fbf.ui.orchestration.api_client import ServiceError


class HealthResponse(BaseModel):
    """Health status response payload."""

    status: str
    version: str
    core_version: str | None


class SupervisorResponse(BaseModel):
    """Whether something runs the studies of the service. None if the service does not say."""

    running: bool | None


router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def get_health(client: Client) -> HealthResponse:
    """Return the health of the UI, and the fbf-core version of the service, if it says it."""
    try:
        core_version = client.core_version()
    except ServiceError:
        core_version = None
    return HealthResponse(
        status="ok",
        version=ui_version,
        core_version=core_version,
    )


@router.get("/supervisor", response_model=SupervisorResponse)
def get_supervisor(client: Client) -> SupervisorResponse:
    """Ask the service whether it has a supervisor."""
    return SupervisorResponse(running=client.supervisor_running())
