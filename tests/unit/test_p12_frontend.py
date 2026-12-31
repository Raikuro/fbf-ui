"""P12 frontend tests: SWR optimization route, navigation, and form markup."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from fastapi.testclient import TestClient

_EXPECTED_FIELDS: tuple[tuple[str, str, str | None, str], ...] = (
    ("equity-allocation", "equity_allocation", "100", "Equity allocation (%)"),
    ("horizon-years", "horizon_years", "30", "Horizon (years)"),
    ("initial-wealth", "initial_wealth", "1000000", "Initial wealth (EUR)"),
    ("target-success-rate", "target_success_rate", "95", "Target success rate (%)"),
)


class _FormParser(HTMLParser):
    """Collect labels and input attributes from rendered HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.labels: dict[str, str] = {}
        self.inputs: dict[str, dict[str, str]] = {}
        self._label_for: str | None = None
        self._label_parts: list[str] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if tag == "label" and "for" in attributes:
            self._label_for = attributes["for"]
            self._label_parts = []
        elif tag == "input" and "id" in attributes:
            self.inputs[attributes["id"]] = attributes

    def handle_data(self, data: str) -> None:
        if self._label_for is not None:
            self._label_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self._label_for is not None:
            self.labels[self._label_for] = " ".join(
                "".join(self._label_parts).split()
            )
            self._label_for = None
            self._label_parts = []


def _parse_form(html: str) -> _FormParser:
    parser = _FormParser()
    parser.feed(html)
    return parser


def test_optimize_route_renders_page(client: TestClient) -> None:
    response = client.get("/optimize")
    assert response.status_code == 200
    html = response.text
    assert "<title>SWR Optimization — FIRE Backtesting Framework</title>" in html
    assert 'href="/optimize" class="nav-link active"' in html
    assert 'id="swr-form"' in html


def test_nav_link_swr_follows_run(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    nav_start = html.index('<nav>')
    nav_end = html.index("</nav>", nav_start)
    nav = html[nav_start:nav_end]
    assert 'href="/optimize"' in nav
    assert ">SWR</a>" in nav
    run_index = nav.index('href="/runs"')
    optimize_index = nav.index('href="/optimize"')
    compare_index = nav.index('href="/compare"')
    assert run_index < optimize_index < compare_index


def test_form_fields_have_labels_and_defaults(client: TestClient) -> None:
    response = client.get("/optimize")
    assert response.status_code == 200
    parsed = _parse_form(response.text)
    for field_id, api_field, default, label in _EXPECTED_FIELDS:
        assert field_id in parsed.inputs, f"missing input {field_id}"
        assert parsed.labels.get(field_id) == label
        attributes = parsed.inputs[field_id]
        assert attributes.get("name") == api_field
        assert attributes.get("data-api-field") == api_field
        if default is None:
            assert "value" not in attributes
        else:
            assert attributes.get("value") == default


def test_form_states_fixed_real_policy_and_range(client: TestClient) -> None:
    response = client.get("/optimize")
    assert "FixedRealWithdrawalPolicy" in response.text
    assert "0% to 10%" in response.text
    assert "0.1 percentage points" in response.text
    assert (
        '<button type="button" id="swr-update-target" '
        'class="swr-button swr-button-secondary" hidden>Update target</button>'
    ) in response.text
    assert (
        '<a id="swr-run-link" class="link-button" href="#" hidden>View run</a>'
    ) in response.text


def test_accessibility_and_chart_markup(client: TestClient) -> None:
    response = client.get("/optimize")
    assert response.status_code == 200
    html = response.text
    # The warning of every page, and the progress of this one.
    assert html.count('role="status"') == 2
    assert '<div id="supervisor-warning" class="supervisor-warning" role="status"></div>' in html
    assert (
        '<div id="swr-progress-text" class="swr-progress-text" '
        'role="status" aria-live="polite"></div>'
    ) in html
    assert '<div id="swr-progress" class="card" hidden>' in html
    assert 'role="alert"' in html
    assert 'role="img"' in html
    assert "swr-curve-chart" in html
    assert "swr-histogram-chart" in html
    assert 'aria-label="Line chart' in html
    assert 'aria-label="Histogram' in html
    assert html.count('class="swr-chart-container') == 2
    assert re.search(r'class="swr-chart-container[^>]* hidden', html) is None
    assert html.count('<details class="swr-details">') == 2
    assert '<details class="swr-details" open>' not in html
    assert "swr-curve-table" in html
    assert "swr-histogram-table" in html
    assert (
        '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>'
    ) in html
    assert "chart.js@4.4.7" in html
    assert '<div id="swr-chart-notice" class="swr-notice" hidden></div>' in html


def test_form_fields_have_error_regions(client: TestClient) -> None:
    response = client.get("/optimize")
    assert response.status_code == 200
    parsed = _parse_form(response.text)
    for field_id, _, _, _ in _EXPECTED_FIELDS:
        assert f'id="{field_id}-error"' in response.text
        assert parsed.inputs[field_id].get("name") is not None
