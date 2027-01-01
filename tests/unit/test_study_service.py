"""Tests for StudyService configuration editing, validation, and preview."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

import pytest
import yaml
from support import FakeService

from fbf.ui.orchestration.api_client import ApiClient, ServiceError
from fbf.ui.orchestration.study_service import (
    PathForbiddenError,
    StudyConfigDTO,
    StudyPlanPreviewDTO,
    StudyService,
    _settings_not_in_form,
)

BASE_YAML = """\
metadata:
  name: Round Trip
  description: Editable study
  version: "1.0"
dataset:
  identifier: sample
allocation_policy:
  type: ConstantAllocationPolicy
  equity_allocation: [0.6, 0.8]
withdrawal_policy:
  type: FixedRealWithdrawalPolicy
  withdrawal_rate: [0.04]
cohorts:
  horizon_years: [30]
final_value_target: [100000]
"""


@pytest.fixture
def api(service: FakeService) -> ApiClient:
    service.read_studies()
    return ApiClient(service.url)


def _config(**changes: Any) -> StudyConfigDTO:
    values: dict[str, Any] = {
        "name": "Test Study",
        "description": "A valid test study",
        "version": "1.0",
        "allocation_policy_type": "ConstantAllocationPolicy",
        "allocation_policy_values": [0.6],
        "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
        "withdrawal_policy_values": [0.04],
        "horizon_years": [30],
    }
    values.update(changes)
    return StudyConfigDTO(**values)


def _estimate(simulations: int = 10) -> dict[str, object]:
    return {
        "study_name": "Test Study",
        "simulations": simulations,
        "run_bytes": 1000,
        "batch_units": 5,
        "batch_bytes": 500,
        "batches": 2,
        "workers": 2,
    }


def test_config_dto_to_canonical_dict_minimal(api: ApiClient) -> None:
    canonical = StudyService().config_dto_to_canonical_dict(_config(), api)
    assert canonical["metadata"]["name"] == "Test Study"
    assert "dataset" not in canonical
    assert canonical["allocation_policy"] == {
        "type": "ConstantAllocationPolicy",
        "equity_allocation": [0.6],
    }
    assert canonical["withdrawal_policy"]["withdrawal_rate"] == [0.04]
    assert canonical["cohorts"]["horizon_years"] == [30]
    assert "final_value_target" not in canonical


def test_source_settings_are_preserved(api: ApiClient) -> None:
    service = StudyService()
    dto = service.parse_yaml_text(BASE_YAML, api)
    canonical = service.config_dto_to_canonical_dict(dto, api)
    assert canonical["dataset"] == {"identifier": "sample"}
    assert canonical["final_value_target"] == [100000]


def test_parse_server_file_resolves_data_relative_to_study_and_keeps_hashes(
    api: ApiClient, service: FakeService, tmp_path: Any
) -> None:
    study_dir = tmp_path / "studies"
    data_dir = study_dir / "data"
    data_dir.mkdir(parents=True)
    content = b"date,cpi\n2020-01-01,1.0"
    data_file = data_dir / "cpi.csv"
    data_file.write_bytes(content)
    raw = yaml.safe_load(BASE_YAML)
    raw["dataset"]["files"] = {"cpi": "data/cpi.csv"}
    (study_dir / "study.yaml").write_text(
        yaml.safe_dump(raw, sort_keys=False), encoding="utf-8"
    )
    study_service = StudyService(tmp_path)

    dto = study_service.parse_server_file("studies/study.yaml", api)
    digest = hashlib.sha256(content).hexdigest()

    assert yaml.safe_load(dto.source_yaml or "")["dataset"]["files"] == {"cpi": digest}
    data_file.unlink()
    canonical = study_service.config_dto_to_canonical_dict(dto, api)
    assert canonical["dataset"]["files"] == {"cpi": digest}
    assert [request.path for request in service.requests].count("/files") == 1


def test_parse_yaml_text_resolves_files_from_workspace_root(
    api: ApiClient, service: FakeService, tmp_path: Any
) -> None:
    (tmp_path / "data").mkdir()
    content = b"date,cpi\n2020-01-01,1.0"
    (tmp_path / "data" / "cpi.csv").write_bytes(content)
    raw = yaml.safe_load(BASE_YAML)
    raw["dataset"]["files"] = {"cpi": "data/cpi.csv"}

    dto = StudyService(tmp_path).parse_yaml_text(
        yaml.safe_dump(raw, sort_keys=False), api
    )

    assert yaml.safe_load(dto.source_yaml or "")["dataset"]["files"]["cpi"] == (
        hashlib.sha256(content).hexdigest()
    )
    assert [request.path for request in service.requests].count("/files") == 1


def test_editing_one_field_keeps_the_others(api: ApiClient) -> None:
    service = StudyService()
    dto = service.parse_yaml_text(BASE_YAML, api).model_copy(
        update={"withdrawal_policy_values": [0.05]}
    )
    canonical = service.config_dto_to_canonical_dict(dto, api)
    assert canonical["withdrawal_policy"]["withdrawal_rate"] == [0.05]
    assert canonical["allocation_policy"]["equity_allocation"] == [0.6, 0.8]


def test_unknown_dto_field_is_rejected() -> None:
    with pytest.raises(ValueError):
        StudyConfigDTO.model_validate({"name": "Unknown", "data_dir": "."})


def test_validate_config_dto_uses_service_estimate(service: FakeService) -> None:
    service.read_studies()
    service.answer("POST", "/estimates", _estimate(10))
    result = StudyService().validate_config_dto(
        _config(), ApiClient(service.url)
    )
    assert result.is_valid is True
    assert result.unit_count == 10
    assert result.errors == []
    assert [request.path for request in service.requests] == ["/definitions", "/estimates"]


def test_validate_config_dto_core_error_is_invalid(service: FakeService) -> None:
    service.refuse("POST", "/definitions", 400, "unknown allocation policy")
    result = StudyService().validate_config_dto(
        _config(allocation_policy_type="INVALID_TYPE"),
        ApiClient(service.url),
    )
    assert result.is_valid is False
    assert result.errors == ["unknown allocation policy"]
    assert [request.path for request in service.requests] == ["/definitions"]


def test_validate_config_dto_service_refusal_is_invalid(
    service: FakeService,
) -> None:
    service.read_studies()
    service.refuse("POST", "/estimates", 422, "the study cannot run")
    result = StudyService().validate_config_dto(
        _config(), ApiClient(service.url)
    )
    assert result.is_valid is False
    assert result.errors == ["the study cannot run"]


def test_validate_config_dto_service_outage_is_not_invalid() -> None:
    client = ApiClient("http://127.0.0.1:1")
    with pytest.raises(ServiceError):
        StudyService().validate_config_dto(_config(), client)


def test_preview_study_plan_uses_service_estimate(service: FakeService) -> None:
    service.read_studies()
    service.answer("POST", "/estimates", _estimate(12))
    preview = StudyService().preview_study_plan(
        _config(
            final_value_target_values=[100000.0],
        ),
        ApiClient(service.url),
    )
    assert isinstance(preview, StudyPlanPreviewDTO)
    assert preview.num_parameter_configs == 1
    assert preview.total_simulation_units == 12
    assert preview.initial_wealth == "1000000.00"
    assert [axis.name for axis in preview.parameter_axes] == [
        "equity_allocation",
        "withdrawal_rate",
        "horizon_years",
        "final_value_target",
    ]


def test_preview_study_plan_keeps_other_settings(api: ApiClient) -> None:
    service = StudyService()
    dto = service.parse_yaml_text(BASE_YAML, api)
    assert _settings_not_in_form(
        service.config_dto_to_canonical_dict(dto, api)
    ) is not None


def test_path_forbidden() -> None:
    with pytest.raises(PathForbiddenError):
        StudyService().resolve_permitted_path("../outside")


def test_definition_text_uses_initial_wealth(api: ApiClient) -> None:
    text = StudyService().definition_text(_config(), api, Decimal("1234.50"))
    assert json.loads(text)["initial_wealth"] == "1234.50"


def test_config_dto_to_canonical_dict_with_optional_targets(api: ApiClient) -> None:
    canonical = StudyService().config_dto_to_canonical_dict(
        _config(final_value_target_values=[100000.0]), api
    )
    assert canonical["final_value_target"] == [100000.0]


@pytest.mark.parametrize(
    "changes",
    [
        {"allocation_policy_type": "INVALID_TYPE"},
        {"horizon_years": [0]},
    ],
)
def test_invalid_config_is_rejected_by_core(
    service: FakeService, changes: dict[str, Any]
) -> None:
    service.refuse("POST", "/definitions", 400, "refused by Core")
    result = StudyService().validate_config_dto(
        _config(**changes),
        ApiClient(service.url),
    )
    assert result.is_valid is False
    assert result.errors == ["refused by Core"]


def test_canonical_dict_is_reversible(api: ApiClient) -> None:
    dto = StudyConfigDTO(
        name="Test Study",
        description="Test description",
        version="1.0",
        allocation_policy_type="ConstantAllocationPolicy",
        allocation_policy_values=[0.6, 0.7],
        withdrawal_policy_type="FixedRealWithdrawalPolicy",
        withdrawal_policy_values=[0.04],
        horizon_years=[30, 40],
        final_value_target_values=[100000.0],
    )
    canonical = StudyService().config_dto_to_canonical_dict(dto, api)
    assert canonical["metadata"]["name"] == dto.name
    assert canonical["metadata"]["description"] == dto.description
    assert canonical["allocation_policy"]["equity_allocation"] == dto.allocation_policy_values
    assert canonical["withdrawal_policy"]["withdrawal_rate"] == dto.withdrawal_policy_values
    assert canonical["cohorts"]["horizon_years"] == dto.horizon_years
    assert canonical["final_value_target"] == dto.final_value_target_values
