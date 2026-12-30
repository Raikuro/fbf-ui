"""Unit tests for presentation web routes, template rendering, and static assets."""

from __future__ import annotations

import os

from fastapi.testclient import TestClient
from fbf.core import __version__ as core_version

from fbf.ui import __version__ as ui_version
from fbf.ui.main import create_app


def test_dashboard_route(client: TestClient) -> None:
    """Verify GET / renders dashboard with active nav state and version metadata."""
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "<title>Dashboard — FIRE Backtesting Framework</title>" in html
    assert 'class="nav-link active"' in html
    assert 'href="/" class="nav-link active"' in html
    assert 'href="/study" class="nav-link "' in html
    assert f"v{ui_version}" in html
    assert f"v{core_version}" in html
    assert 'href="/static/css/app.css"' in html


def test_study_route(client: TestClient) -> None:
    """Verify GET /study renders study page with study nav active."""
    response = client.get("/study")
    assert response.status_code == 200
    html = response.text
    assert "<title>Study Configuration — FIRE Backtesting Framework</title>" in html
    assert 'href="/study" class="nav-link active"' in html
    assert 'href="/" class="nav-link "' in html
    assert 'href="/runs" class="nav-link "' in html
    assert "Phase P5" in html


def test_run_route(client: TestClient) -> None:
    """Verify GET /runs renders the runs page with runs nav active."""
    response = client.get("/runs")
    assert response.status_code == 200
    html = response.text
    assert "<title>Runs — FIRE Backtesting Framework</title>" in html
    assert 'href="/runs" class="nav-link active"' in html
    assert 'href="/study" class="nav-link "' in html


def test_run_detail_route(client: TestClient) -> None:
    """Verify GET /runs/{id} renders one run with the UUID in the page."""
    run_id = "11111111-1111-4111-8111-111111111111"
    response = client.get(f"/runs/{run_id}")
    assert response.status_code == 200
    html = response.text
    assert "<title>Run — FIRE Backtesting Framework</title>" in html
    assert 'href="/runs" class="nav-link active"' in html
    assert run_id in html


def test_result_detail_route(client: TestClient) -> None:
    """Verify GET /results/{id} renders the results page with the UUID."""
    run_id = "11111111-1111-4111-8111-111111111111"
    response = client.get(f"/results/{run_id}")
    assert response.status_code == 200
    html = response.text
    assert "<title>Results — FIRE Backtesting Framework</title>" in html
    assert 'href="/results" class="nav-link active"' in html
    assert run_id in html


def test_results_route(client: TestClient) -> None:
    """Verify GET /results renders results page with results nav active."""
    response = client.get("/results")
    assert response.status_code == 200
    html = response.text
    assert "<title>Results &amp; Visualization — FIRE Backtesting Framework</title>" in html
    assert 'href="/results" class="nav-link active"' in html
    assert 'href="/runs" class="nav-link "' in html


def test_compare_route(client: TestClient) -> None:
    """Verify GET /compare renders compare page with compare nav active."""
    response = client.get("/compare")
    assert response.status_code == 200
    html = response.text
    assert "<title>Strategy Comparator — FIRE Backtesting Framework</title>" in html
    assert 'href="/compare" class="nav-link active"' in html


def test_removed_run_and_persistence_routes(client: TestClient) -> None:
    """Verify the old /run and /persistence pages are gone."""
    assert client.get("/run").status_code == 404
    assert client.get("/persistence").status_code == 404
    assert client.get("/persistence/experiments/test-id-123").status_code == 404


def test_invalid_run_and_result_uuids_return_422(client: TestClient) -> None:
    """Verify run and result presentation routes require a UUID."""
    assert client.get("/runs/not-a-uuid").status_code == 422
    assert client.get("/results/not-a-uuid").status_code == 422


def test_static_css_served(client: TestClient) -> None:
    """Verify static CSS stylesheet is served with text/css content type."""
    response = client.get("/static/css/app.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert "--bg-main:" in response.text


def test_cwd_independence(tmp_path: object) -> None:
    """Verify package-relative template and static loading works from arbitrary CWD."""
    original_cwd = os.getcwd()
    try:
        os.chdir(str(tmp_path))
        app = create_app()
        with TestClient(app, base_url="http://localhost") as test_client:
            res = test_client.get("/")
            assert res.status_code == 200
            assert "<title>Dashboard — FIRE Backtesting Framework</title>" in res.text
            css_res = test_client.get("/static/css/app.css")
            assert css_res.status_code == 200
    finally:
        os.chdir(original_cwd)
