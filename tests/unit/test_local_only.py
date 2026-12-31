"""The server answers only requests of this computer."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from support import UUID, FakeService, run_answer


@pytest.mark.parametrize("path", ["/", "/runs", "/api/v1/runs", "/static/css/app.css", "/docs"])
@pytest.mark.parametrize(
    "host",
    ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "localhost@evil.example",
     "evil.example@localhost", "localhost:port", ""],
)
def test_foreign_host_is_refused_on_every_route(
    client: TestClient, service: FakeService, path: str, host: str
) -> None:
    response = client.get(path, headers={"Host": host})
    assert response.status_code == 403
    assert response.json()["detail"]["error"]["code"] == "FORBIDDEN_HOST"
    assert service.requests == []


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.1:8000", "localhost:8000", "LOCALHOST"])
def test_local_host_is_accepted(client: TestClient, host: str) -> None:
    assert client.get("/api/v1/health", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize(
    "path", ["/api/v1/runs", "/api/v1/optimize", f"/api/v1/runs/{UUID}/cancel"]
)
@pytest.mark.parametrize(
    "origin", ["https://evil.example", "http://localhost.evil.example", "null"]
)
def test_foreign_origin_cannot_submit_or_cancel(
    client: TestClient, service: FakeService, path: str, origin: str
) -> None:
    response = client.post(path, json={}, headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json()["detail"]["error"]["code"] == "FORBIDDEN_ORIGIN"
    assert service.requests == []


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://127.0.0.1:8000"}])
def test_local_or_missing_origin_can_cancel(
    client: TestClient, service: FakeService, headers: dict[str, str]
) -> None:
    service.answer("POST", f"/runs/{UUID}/cancel", run_answer(state="cancelled"))
    response = client.post(f"/api/v1/runs/{UUID}/cancel", headers=headers)
    assert response.status_code == 200


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "http://localhost.evil.example", "null"]
)
def test_foreign_origin_cannot_delete(
    client: TestClient, service: FakeService, origin: str
) -> None:
    response = client.delete(
        f"/api/v1/runs/{UUID}", headers={"Origin": origin}
    )
    assert response.status_code == 403
    assert response.json()["detail"]["error"]["code"] == "FORBIDDEN_ORIGIN"
    assert service.requests == []


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://127.0.0.1:8000"}])
def test_local_or_missing_origin_can_delete(
    client: TestClient, service: FakeService, headers: dict[str, str]
) -> None:
    service.answer("DELETE", f"/runs/{UUID}", None, 204)
    response = client.delete(f"/api/v1/runs/{UUID}", headers=headers)
    assert response.status_code == 204
