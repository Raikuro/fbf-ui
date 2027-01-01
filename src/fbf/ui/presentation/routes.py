"""Presentation web routes serving server-rendered HTML views."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from fbf.ui import __version__ as ui_version
from fbf.ui.orchestration.api_client import ApiClient, ServiceError

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)

presentation_router = APIRouter()


def _core_engine(client: ApiClient) -> str:
    """Say which fbf-core runs the studies: that of the service."""
    try:
        return f"v{client.core_version()}"
    except ServiceError as error:
        if error.code == "service_unavailable":
            return "unknown, because fbf-api does not answer"
        return f"unknown, because fbf-api says: {error.message}"


def _common_context(request: Request, page_title: str, active_section: str) -> dict[str, object]:
    """Construct standard Jinja2 rendering context."""
    return {
        "request": request,
        "page_title": page_title,
        "active_section": active_section,
        "core_engine": _core_engine(request.app.state.api),
        "ui_version": ui_version,
    }


@presentation_router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """Render dashboard page."""
    context = _common_context(request, page_title="Dashboard", active_section="dashboard")
    return templates.TemplateResponse(request, "dashboard.html", context)


@presentation_router.get("/study")
def study_view() -> RedirectResponse:
    """Redirect to the study configuration editor."""
    return RedirectResponse("/study/edit")


@presentation_router.get("/study/edit", response_class=HTMLResponse)
def study_edit_view(request: Request) -> HTMLResponse:
    """Render structured configuration editor page."""
    context = _common_context(
        request, page_title="Edit Study Configuration", active_section="study"
    )
    return templates.TemplateResponse(request, "study/edit.html", context)


@presentation_router.get("/runs", response_class=HTMLResponse)
def runs_view(request: Request) -> HTMLResponse:
    """Render the list of runs."""
    context = _common_context(request, page_title="Runs", active_section="runs")
    return templates.TemplateResponse(request, "runs.html", context)


@presentation_router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_detail_view(request: Request, run_id: UUID) -> HTMLResponse:
    """Render one run."""
    context = _common_context(request, page_title="Run", active_section="runs")
    context["run_id"] = str(run_id)
    return templates.TemplateResponse(request, "runs/detail.html", context)


@presentation_router.get("/optimize", response_class=HTMLResponse)
def optimize_view(request: Request) -> HTMLResponse:
    """Render SWR optimization page."""
    context = _common_context(
        request, page_title="SWR Optimization", active_section="optimize"
    )
    return templates.TemplateResponse(request, "optimize.html", context)


@presentation_router.get("/results")
def results_view() -> RedirectResponse:
    """Redirect to the runs list."""
    return RedirectResponse("/runs")


@presentation_router.get("/compare", response_class=HTMLResponse)
def compare_view(request: Request) -> HTMLResponse:
    """Render strategy comparator page."""
    context = _common_context(
        request, page_title="Strategy Comparator", active_section="compare"
    )
    return templates.TemplateResponse(request, "compare.html", context)


@presentation_router.get("/results/{run_id}", response_class=HTMLResponse)
def result_detail_view(request: Request, run_id: UUID) -> HTMLResponse:
    """Render the results page for a run."""
    context = _common_context(
        request, page_title="Results", active_section="runs"
    )
    context["run_id"] = str(run_id)
    return templates.TemplateResponse(request, "results/detail.html", context)
