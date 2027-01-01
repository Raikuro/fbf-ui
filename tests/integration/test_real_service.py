"""The UI against a real fbf-api, with its supervisor and an empty PostgreSQL.

It needs Docker, and a checkout of fbf-core next to this repository with its service installed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
import yaml
from fastapi.testclient import TestClient
from real_service import (
    _STUDY,
    STUDY_FILES,
    RealService,
    _completed,
    _get,
    _package,
    _post,
    real_service,
)
from study_yamls import STUDY_YAMLS

from fbf.ui.main import create_app
from fbf.ui.orchestration.api_client import ApiClient, DefinitionAnswer
from fbf.ui.orchestration.study_file import define, load_yaml, send_files
from fbf.ui.orchestration.study_yaml import study_yaml
from fbf.ui.settings import Settings


@pytest.fixture(scope="module")
def service(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RealService]:
    with real_service(tmp_path_factory.mktemp("service")) as service:
        yield service


@pytest.fixture(scope="module")
def ui(service: RealService) -> Iterator[TestClient]:
    app = create_app(Settings(service.url))
    with TestClient(app, base_url="http://localhost") as client:
        service.wait_until(
            lambda: client.get("/api/v1/runs").status_code == 200,
            "the UI did not reach the service",
        )
        yield client


@pytest.fixture(scope="module")
def api(service: RealService, ui: TestClient) -> ApiClient:
    return ApiClient(service.url)


def _read(api: ApiClient, text: str) -> DefinitionAnswer:
    return define(api, load_yaml(text))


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
    assert manifest["initial_wealth"] == {"amount": "1000000", "currency": "EUR"}
    assert "definition.json" not in first

    form = _post(ui, "/study/parse-text", {"yaml_content": first["study.yaml"]})
    again = _post(ui, "/runs", form, 201)
    assert again["definition_hash"] == manifest["definition_hash"]
    _completed(ui, again["uuid"])
    second = _package(ui, again["uuid"])
    for name in ("study.yaml", "summary.csv", "outcomes.csv"):
        assert second[name] == first[name]


def test_study_owned_cpi_file_is_in_the_run_package(
    ui: TestClient,
    service: RealService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "study"
    workspace.mkdir()
    cpi_content = (service.data_dir / "cpi.csv").read_bytes()
    (workspace / "cpi.csv").write_bytes(cpi_content)
    (workspace / "study.yaml").write_text(
        _STUDY + "dataset:\n  files:\n    cpi: cpi.csv\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        "fbf.ui.api.study._service._workspace_root", workspace.resolve()
    )

    form = _post(ui, "/study/parse-path", {"path": "study.yaml"})
    uuid = _post(ui, "/runs", form, 201)["uuid"]
    _completed(ui, uuid)
    package = _package(ui, uuid)
    exported_study = yaml.safe_load(package["study.yaml"])

    assert package["data/cpi.csv"].encode() == cpi_content
    assert exported_study["dataset"]["files"]["cpi"] == "data/cpi.csv"
    assert json.loads(package["manifest.json"])["study_repeats_run"]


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


@pytest.mark.parametrize("study_file", STUDY_FILES, ids=lambda path: path.name)
def test_example_study_survives_dto_json_and_yaml_export(
    ui: TestClient, api: ApiClient, study_file: Path
) -> None:
    original = study_file.read_text(encoding="utf-8")
    study = load_yaml(original)
    if "files" in study.get("dataset", {}):
        # Text has no folder, so a study with paths is pasted here with the hashes of its files.
        sent = send_files(api, study, lambda name: (study_file.parent / name).read_bytes())
        original = yaml.safe_dump(sent, sort_keys=False)
    form = _post(ui, "/study/parse-text", {"yaml_content": original})
    exported = _post(ui, "/study/export", form)["yaml_content"]

    definition = _read(api, original)["definition"]
    assert _read(api, exported)["definition"] == definition
    assert _read(api, study_yaml(_read(api, original)["study"]))["definition"] == definition


def test_study_example_files_are_available() -> None:
    assert STUDY_FILES


@pytest.mark.parametrize("raw_yaml", STUDY_YAMLS)
def test_study_yaml_round_trips_all_supported_mappings(api: ApiClient, raw_yaml: str) -> None:
    original = _read(api, raw_yaml)

    exported = study_yaml(original["study"])

    assert _read(api, exported)["definition_hash"] == original["definition_hash"]


def _config(api: ApiClient, text: str) -> dict[str, Any]:
    config: dict[str, Any] = json.loads(_read(api, text)["definition"])["config"]
    return config


def test_study_yaml_covers_every_configuration_field(api: ApiClient) -> None:
    baseline = _config(api, STUDY_YAMLS[0])
    configs = [_config(api, text) for text in STUDY_YAMLS]
    # A loan with a variable rate makes the newest format, which has every field.
    every = next(config for config in configs if "review_months" in str(config.get("loans")))
    non_default = {
        key
        for config in configs
        for key, value in config.items()
        if key not in baseline or value != baseline[key]
    }

    assert non_default == set(every)


def test_study_yaml_covers_every_nested_field(api: ApiClient) -> None:
    def text_with(part: str) -> str:
        return next(text for text in STUDY_YAMLS if part in text)

    default = _config(api, STUDY_YAMLS[0] + "dataset: {}\n")["projection_config"]
    changed = _config(api, text_with("projection:"))["projection_config"]
    for name in ("inflation", "ffr"):
        assert all(changed[name][key] != value for key, value in default[name].items())
    assert all(changed[key] != value for key, value in default.items())

    rule = _config(api, text_with("on_track:"))["debt_on_track"]
    assert set(rule) == {"portfolio_return", "loan_rate", "final_value_target"}
    for item in _config(api, text_with("experiments:"))["experiments"]:
        assert set(item) == {"id", "withdrawal_rate", "final_value_target"}
    loan_fields = set(_config(api, text_with("loans:"))["loans"][0])
    assert loan_fields == {
        "amount",
        "interest_rate",
        "interest_rate_is_real",
        "repayment",
        "term_years",
        "ltv_enforcement",
        "ltv_is_failure",
        "ltv_limit",
    }
    first, second = _config(api, text_with("review_months:"))["loans"]
    assert set(first) - loan_fields == {"variable_rate", "review_months"}
    assert set(first["variable_rate"]) == {"reference", "spread"}
    assert second["variable_rate"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"allocation_policy_type": "INVALID_TYPE"},
        {"horizon_years": [0]},
    ],
)
def test_core_refuses_an_invalid_form(ui: TestClient, changes: dict[str, Any]) -> None:
    form = _post(ui, "/study/parse-text", {"yaml_content": _STUDY})

    result = _post(ui, "/study/validate-form", form | changes | {"source_yaml": None})

    assert result["is_valid"] is False
    assert result["errors"]


def test_the_core_version_is_that_of_the_service(ui: TestClient, service: RealService) -> None:
    version = httpx2.get(f"{service.url}/health").json()["core_version"]
    assert version
    assert _get(ui, "/health")["core_version"] == version
    assert f"Core Engine: v{version}" in ui.get("/").text


def test_a_stopped_service_is_said_and_the_ui_answers(
    ui: TestClient, service: RealService
) -> None:
    service.stop_serve()
    try:
        page = ui.get("/study/edit")
        assert page.status_code == 200
        assert "Core Engine: unknown, because fbf-api does not answer" in page.text
        assert _get(ui, "/health")["core_version"] is None
        answer = _post(ui, "/study/parse-text", {"yaml_content": _STUDY}, 503)
        assert answer["detail"]["error"]["code"] == "service_unavailable"
    finally:
        service.start_serve()
        service.wait_until(
            lambda: ui.get("/api/v1/runs").status_code == 200, "fbf-api did not come back"
        )
