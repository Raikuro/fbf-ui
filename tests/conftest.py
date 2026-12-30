"""Shared pytest configuration and fixtures for fbf-ui tests."""

from __future__ import annotations

import threading
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from support import FakeService

from fbf.ui.main import create_app
from fbf.ui.settings import Settings


@pytest.fixture
def service() -> Generator[FakeService]:
    """Provide a fake fbf-api served over real HTTP."""
    fake = FakeService()
    thread = threading.Thread(target=fake.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        fake.shutdown()
        fake.server_close()
        thread.join(timeout=5)


@pytest.fixture
def client(service: FakeService) -> Generator[TestClient]:
    """Provide a TestClient pointed at the fake service."""
    app = create_app(Settings(api_url=service.url))
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client
