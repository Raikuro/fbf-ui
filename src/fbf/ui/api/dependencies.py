"""FastAPI dependencies shared by the API routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from fbf.ui.orchestration.api_client import ApiClient


def get_client(request: Request) -> ApiClient:
    """Return the API client stored on the application."""
    client: ApiClient = request.app.state.api
    return client


Client = Annotated[ApiClient, Depends(get_client)]
