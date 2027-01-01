"""Unit tests for health endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from support import CORE_VERSION, FakeService

from fbf.ui import __version__ as expected_ui_version
from fbf.ui.main import create_app
from fbf.ui.settings import Settings


def test_health_endpoint(client: TestClient) -> None:
    """Verify /api/v1/health returns status 200 and the Core version of the service."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == expected_ui_version
    assert data["core_version"] == CORE_VERSION


@pytest.mark.parametrize("status", [None, 503])
def test_health_answers_when_the_service_does_not_say_its_version(
    service: FakeService, status: int | None
) -> None:
    url = "http://127.0.0.1:1"
    if status is not None:
        service.refuse("GET", "/health", status, "the database does not answer")
        url = service.url
    with TestClient(create_app(Settings(url)), base_url="http://localhost") as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": expected_ui_version,
        "core_version": None,
    }


@pytest.mark.parametrize(
    ("health", "running"),
    [({"supervisor_running": True}, True), ({"supervisor_running": False}, False), ({}, None)],
)
def test_supervisor_endpoint_says_what_the_service_says(
    client: TestClient, service: FakeService, health: dict[str, bool], running: bool | None
) -> None:
    service.answer("GET", "/health", health)
    response = client.get("/api/v1/supervisor")
    assert response.status_code == 200
    assert response.json() == {"running": running}
