"""Root API router combining all v1 endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from fbf.ui.api.compare import router as compare_router
from fbf.ui.api.health import router as health_router
from fbf.ui.api.optimize import router as optimize_router
from fbf.ui.api.runs import router as runs_router
from fbf.ui.api.study import router as study_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router, tags=["health"])
api_v1_router.include_router(study_router, tags=["study"])
api_v1_router.include_router(runs_router, tags=["runs"])
api_v1_router.include_router(optimize_router, tags=["optimize"])
api_v1_router.include_router(compare_router)
