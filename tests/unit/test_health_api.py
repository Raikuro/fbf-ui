"""Unit tests for health endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from fbf.core import __version__ as expected_core_version
from support import FakeService

from fbf.ui import __version__ as expected_ui_version


def test_health_endpoint(client: TestClient) -> None:
    """Verify /api/v1/health returns status 200 and actual installed core version."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == expected_ui_version
    assert data["core_version"] == expected_core_version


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
