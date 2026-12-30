"""The UI against a real fbf-api, with its supervisor and an empty PostgreSQL.

It needs Docker and an installed checkout of fbf-api next to this repository, or in ``FBF_API_DIR``.
"""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fbf.core
import pytest
from fastapi.testclient import TestClient

from fbf.ui.main import create_app
from fbf.ui.settings import Settings

_SERVICE = Path(
    os.environ.get("FBF_API_DIR") or Path(__file__).resolve().parents[3] / "fbf-api"
).resolve()
_DATA_DIR = Path(fbf.core.__file__).resolve().parents[3] / "data" / "inputs" / "ern"
_DEADLINE_SECONDS = 60

if not (_SERVICE / ".venv" / "bin" / "fbf-api").exists() or not _DATA_DIR.is_dir():
    pytest.skip("needs checkouts of fbf-api and fbf-core", allow_module_level=True)

# Both end when the input is closed, which also happens if the tests are killed.
_SERVICE_SCRIPT = """
export FBF_API_DATABASE_URL="$FBF_API_TEST_DATABASE_URL"
fbf-api serve & fbf-api work &
read -r _
kill $(jobs -p); wait
"""
# 132 cohorts of 30 years, and fewer of 60 because the last ones have no data.
_STUDY = """\
metadata: {name: Two horizons}
cohorts: {horizon_years: [30, 60], start_date: 1960-01-01, end_date: 1970-12-01}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.60, 0.75]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
"""


@pytest.fixture(scope="module")
def ui(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    directory = tmp_path_factory.mktemp("service")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    settings = directory / "fbf-api.toml"
    settings.write_text(
        f"data_dir = {json.dumps(str(_DATA_DIR))}\nport = {port}\n"
        "memory_limit_mb = 2048\nmax_workers = 4\n"
    )
    environment = os.environ | {
        "FBF_API_CONFIG": str(settings),
        "PATH": f"{_SERVICE / '.venv' / 'bin'}:{os.environ['PATH']}",
        # Not the one of the tests, which has the UI.
        "PYTHONPATH": os.environ.get("FBF_CORE_SRC", ""),
    }
    log = directory / "service.log"
    with log.open("wb") as output:
        process = subprocess.Popen(
            [_SERVICE / "tools" / "test-database.sh", "bash", "-c", _SERVICE_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=output,
            env=environment,
        )
    try:
        app = create_app(Settings(f"http://127.0.0.1:{port}"))
        with TestClient(app, base_url="http://localhost") as client:
            end = time.monotonic() + _DEADLINE_SECONDS
            while client.get("/api/v1/runs").status_code != 200:
                assert time.monotonic() < end and process.poll() is None, log.read_text()
                time.sleep(0.2)
            yield client
    finally:
        process.communicate(timeout=_DEADLINE_SECONDS)


def _get(ui: TestClient, path: str) -> Any:
    response = ui.get(f"/api/v1{path}")
    assert response.status_code == 200, response.text
    return response.json()


def _post(ui: TestClient, path: str, body: dict[str, Any], status: int = 200) -> Any:
    response = ui.post(f"/api/v1{path}", json=body)
    assert response.status_code == status, response.text
    return response.json()


def _completed(ui: TestClient, uuid: str) -> None:
    end = time.monotonic() + _DEADLINE_SECONDS
    while (run := _get(ui, f"/runs/{uuid}"))["state"] != "completed":
        assert run["state"] in ("queued", "running") and time.monotonic() < end, run
        time.sleep(0.2)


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


def _package(ui: TestClient, uuid: str) -> dict[str, str]:
    response = ui.get(f"/api/v1/runs/{uuid}/package")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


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
