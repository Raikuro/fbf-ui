"""The UI against a real fbf-api, with its supervisor and an empty PostgreSQL.

It needs Docker and an installed checkout of fbf-api next to this repository, or in ``FBF_API_DIR``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from real_service import (
    _STUDY,
    _completed,
    _get,
    _package,
    _post,
    real_service,
)

from fbf.ui.main import create_app
from fbf.ui.settings import Settings


@pytest.fixture(scope="module")
def ui(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    with real_service(tmp_path_factory.mktemp("service")) as service:
        app = create_app(Settings(service.url))
        with TestClient(app, base_url="http://localhost") as client:
            service.wait_until(
                lambda: client.get("/api/v1/runs").status_code == 200,
                "the UI did not reach the service",
            )
            yield client


def test_search_gives_the_figures_of_ern(ui: TestClient) -> None:
    request = {"equity_allocation": "1", "horizon_years": 30}
    uuid = _post(ui, "/optimize", request, 201)["uuid"]
    _completed(ui, uuid)

    result = _get(ui, f"/optimize/{uuid}/result?target_success_rate=0.95")["result"]
    assert len(result["points"]) == 101
    point = result["points"][40]
    assert point == point | {
        "withdrawal_rate": 0.04,
        "total_cohorts": 2099,
        "depletion_success_count": 2060,
        "preservation_success_count": 1778,
    }
    assert [(item["status"], item["withdrawal_rate"]) for item in result["solutions"]] == [
        ("found", 0.043),
        ("found", 0.032),
    ]
    assert result["initial_wealth"] == 1_000_000

    wealth = _get(ui, f"/optimize/{uuid}/distribution?withdrawal_rate=0.04")
    assert wealth["total_cohorts"] == 2099
    assert wealth["depletion_probability"] == pytest.approx(39 / 2099)


def test_a_study_from_its_yaml_to_its_charts(ui: TestClient) -> None:
    form = _post(ui, "/study/parse-text", {"yaml_content": _STUDY})
    validation = _post(ui, "/study/validate-form", form)
    assert validation["is_valid"], validation

    uuid = _post(ui, "/runs", form, 201)["uuid"]
    _completed(ui, uuid)
    assert uuid in [run["uuid"] for run in _get(ui, "/runs")["runs"]]
    configurations = _get(ui, f"/runs/{uuid}/results")["configurations"]
    assert sum(item["simulations"] for item in configurations) == validation["unit_count"]

    for item in configurations:
        path = f"/runs/{uuid}/configurations/{item['configuration_index']}"
        statistics = _get(ui, f"{path}/statistics")
        assert statistics["success_count"] == item["successes"]
        # The service calculates its median by itself.
        assert statistics["terminal_wealth"]["median"] == pytest.approx(
            float(item["median_final_wealth"])
        )
        lowest = _get(ui, f"{path}/trajectories/{statistics['notable_cohorts']['lowest']}")
        assert lowest["final_wealth"] == pytest.approx(float(item["lowest_final_wealth"]))
        assert lowest["months"][0]["wealth"] == 1_000_000

    grid = _get(ui, f"/runs/{uuid}/configurations/0/cohort-grid")
    assert grid["horizons"] == [30, 60]
    filled = sum(cell is not None for row in grid["grid"]["success"] for cell in row)
    assert filled == grid["total_units"]

    full = _get(ui, f"/runs/{uuid}/results")
    with_cape = _get(ui, f"/runs/{uuid}/results?start=cape>0")
    assert with_cape == full


def test_an_exported_study_repeats_its_run(ui: TestClient) -> None:
    form = _post(ui, "/study/parse-text", {"yaml_content": _STUDY + "expense_ratio: 0.0005\n"})
    uuid = _post(ui, "/runs", form, 201)["uuid"]
    _completed(ui, uuid)
    first = _package(ui, uuid)
    manifest = json.loads(first["manifest.json"])
    assert manifest["study_repeats_run"], manifest
    assert manifest["files"]["outcomes.csv"]["rows"] == _get(ui, f"/runs/{uuid}")["units"]

    form = _post(ui, "/study/parse-text", {"yaml_content": first["study.yaml"]})
    again = _post(ui, "/runs", form, 201)
    assert again["definition_hash"] == manifest["definition_hash"]
    _completed(ui, again["uuid"])
    second = _package(ui, again["uuid"])
    for name in ("study.yaml", "summary.csv", "outcomes.csv"):
        assert second[name] == first[name]


def test_run_can_be_paused_resumed_and_is_listed_once(ui: TestClient) -> None:
    form = _post(ui, "/study/parse-text", {"yaml_content": _STUDY})
    uuid = _post(ui, "/runs", form, 201)["uuid"]

    paused = ui.post(f"/api/v1/runs/{uuid}/pause")
    if paused.status_code == 409:
        assert paused.json()["detail"]["error"]["code"] == "run_state"
    else:
        assert paused.status_code == 200, paused.text
        assert paused.json()["state"] == "paused"
        resumed = ui.post(f"/api/v1/runs/{uuid}/resume")
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["state"] in ("queued", "running")

    _completed(ui, uuid)
    assert [run["uuid"] for run in _get(ui, "/runs")["runs"]].count(uuid) == 1


def test_comparison_of_runs(ui: TestClient) -> None:
    uuids = []
    texts = (
        _STUDY,
        _STUDY + "expense_ratio: 0.0005\n",
        _STUDY.replace("start_date: 1960", "start_date: 1965"),
    )
    for text in texts:
        form = _post(ui, "/study/parse-text", {"yaml_content": text})
        uuids.append(_post(ui, "/runs", form, 201)["uuid"])
    for uuid in uuids:
        _completed(ui, uuid)
    results = [_get(ui, f"/runs/{uuid}/results")["configurations"] for uuid in uuids]
    # The one with most failures: 60 years, or the pairs could be empty.
    index = min(range(len(results[0])), key=lambda item: results[0][item]["success_rate"])

    query = "&".join(f"c={uuid}:{index}" for uuid in uuids[:2])
    comparison = _get(ui, f"/compare?{query}")
    assert [item["code"] for item in comparison["warnings"]] == ["settings"]
    assert comparison["different_parameters"] == []
    assert [item["configuration"] for item in comparison["configurations"]] == [
        items[index] for items in results[:2]
    ]

    months = _get(ui, f"/compare/start-months?{query}")
    assert months["warnings"] == []
    only_first, only_second = (len(pair["start_months"]) for pair in months["pairs"])
    # The service counts the successes by itself. The costs can only make more months fail.
    assert only_first == 0
    assert only_second == results[0][index]["successes"] - results[1][index]["successes"] > 0

    # The same month has another index in a run that starts later.
    months = _get(ui, f"/compare/start-months?c={uuids[0]}:{index}&c={uuids[2]}:{index}")
    assert [item["code"] for item in months["warnings"]] == ["start_months"]
    assert len(months["start_months"]) == results[2][index]["simulations"] == 72
    assert months["start_months"][0] == {"month": "1965-01", "cohort_indexes": [60, 0]}
    assert [pair["start_months"] for pair in months["pairs"]] == [[], []]
