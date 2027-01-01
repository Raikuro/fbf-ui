"""Unit tests for presentation web routes, template rendering, and static assets."""

from __future__ import annotations

import os
import re

from fastapi.testclient import TestClient
from support import CORE_VERSION, FakeService

from fbf.ui import __version__ as ui_version
from fbf.ui.main import create_app
from fbf.ui.settings import Settings


def test_dashboard_route(client: TestClient) -> None:
    """Verify GET / renders dashboard with active nav state and version metadata."""
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "<title>Dashboard — FIRE Backtesting Framework</title>" in html
    assert 'class="nav-link active"' in html
    assert 'href="/" class="nav-link active"' in html
    assert 'href="/study/edit" class="nav-link "' in html
    assert f"v{ui_version}" in html
    assert f"Core Engine: v{CORE_VERSION}" in html
    assert f"Core engine: <code>v{CORE_VERSION}</code>" in html
    assert 'href="/static/css/app.css"' in html


def test_study_route(client: TestClient) -> None:
    """Verify GET /study redirects to the study editor."""
    response = client.get("/study", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/study/edit"


def test_run_route(client: TestClient) -> None:
    """Verify GET /runs renders the runs page with runs nav active."""
    response = client.get("/runs")
    assert response.status_code == 200
    html = response.text
    assert "<title>Runs — FIRE Backtesting Framework</title>" in html
    assert 'href="/runs" class="nav-link active"' in html
    assert 'href="/study/edit" class="nav-link "' in html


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
    assert 'href="/runs" class="nav-link active"' in html
    assert run_id in html


def test_results_route(client: TestClient) -> None:
    """Verify GET /results redirects to the runs list."""
    response = client.get("/results", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/runs"


def test_compare_route(client: TestClient) -> None:
    """Verify GET /compare renders compare page with compare nav active."""
    response = client.get("/compare")
    assert response.status_code == 200
    html = response.text
    assert "<title>Strategy Comparator — FIRE Backtesting Framework</title>" in html
    assert 'href="/compare" class="nav-link active"' in html


def test_dashboard_links_to_functional_pages(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    main = response.text.split("<main>", 1)[1].split("</main>", 1)[0]
    for path in ("/study/edit", "/runs", "/optimize", "/compare"):
        assert f'href="{path}"' in main


def test_navigation_has_no_results_entry(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    nav = response.text.split("<nav>", 1)[1].split("</nav>", 1)[0]
    assert 'href="/results"' not in nav


def test_no_page_keeps_placeholder_or_completed_phase_text(
    client: TestClient,
) -> None:
    pages = (
        "/",
        "/study/edit",
        "/runs",
        "/compare",
        "/optimize",
        "/runs/11111111-1111-4111-8111-111111111111",
        "/results/11111111-1111-4111-8111-111111111111",
    )
    for path in pages:
        response = client.get(path)
        assert response.status_code == 200
        for text in ("placeholder-badge", "Scaffolding", "Phase P"):
            assert text not in response.text, f"{text} found on {path}"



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
        # Not the address of the configuration, where a service of the user can be.
        app = create_app(Settings("http://127.0.0.1:1"))
        with TestClient(app, base_url="http://localhost") as test_client:
            res = test_client.get("/")
            assert res.status_code == 200
            assert "<title>Dashboard — FIRE Backtesting Framework</title>" in res.text
            css_res = test_client.get("/static/css/app.css")
            assert css_res.status_code == 200
    finally:
        os.chdir(original_cwd)


def test_each_policy_option_sends_a_different_value(client: TestClient) -> None:
    """Two options with one value would offer a policy that does not exist."""
    html = client.get("/study/edit").text
    for name, expected in (
        ("allocation_policy_type", ["ConstantAllocationPolicy"]),
        ("withdrawal_policy_type", ["FixedRealWithdrawalPolicy", "ConstantWithdrawalPolicy"]),
    ):
        select = re.search(rf'<select[^>]*name="{name}".*?</select>', html, re.DOTALL)
        assert select is not None
        assert re.findall(r'<option value="([^"]+)"', select[0]) == expected


def test_the_pages_say_that_the_service_is_stopped() -> None:
    app = create_app(Settings("http://127.0.0.1:1"))
    with TestClient(app, base_url="http://localhost") as stopped:
        for path in ("/", "/study/edit", "/runs", "/optimize", "/compare"):
            response = stopped.get(path)
            assert response.status_code == 200
            assert "Core Engine: unknown, because fbf-api does not answer" in response.text


def test_the_pages_say_why_the_service_does_not_give_its_version(
    client: TestClient, service: FakeService
) -> None:
    service.refuse("GET", "/health", 503, "the database does not answer")
    response = client.get("/")
    assert response.status_code == 200
    assert "unknown, because fbf-api says: the database does not answer" in response.text
