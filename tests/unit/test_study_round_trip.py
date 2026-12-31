"""Study form DTO round-trip and preservation tests."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from fbf.core.study import StudyConfiguration

from fbf.ui.orchestration.study_service import (
    StudyConfigDTO,
    StudyService,
    _settings_not_in_form,
)

STUDY_EXAMPLES = (
    Path(__file__).resolve().parents[2].parent / "fbf-core" / "examples" / "studies"
)
STUDY_FILES = sorted(STUDY_EXAMPLES.glob("*.yaml")) if STUDY_EXAMPLES.is_dir() else []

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


@pytest.mark.skipif(not STUDY_EXAMPLES.is_dir(), reason="Sibling fbf-core checkout is missing")
def test_study_example_files_are_available() -> None:
    assert STUDY_FILES


@pytest.mark.parametrize("study_file", STUDY_FILES or [None])
def test_example_study_survives_dto_json_and_yaml_export(
    study_file: Path | None,
) -> None:
    if study_file is None:
        pytest.skip("Sibling fbf-core study examples are missing")

    service = StudyService()
    original_yaml = study_file.read_text(encoding="utf-8")
    original = StudyConfiguration.from_mapping(yaml.safe_load(original_yaml))
    dto = service.parse_yaml_text(original_yaml)
    serialized_dto = StudyConfigDTO.model_validate_json(dto.model_dump_json())

    round_trip = StudyConfiguration.from_mapping(
        service.config_dto_to_canonical_dict(serialized_dto)
    )
    exported = service.export_yaml(serialized_dto)
    exported_round_trip = StudyConfiguration.from_mapping(yaml.safe_load(exported))

    assert round_trip == original
    assert exported_round_trip == original


def test_unedited_source_settings_are_preserved() -> None:
    raw = yaml.safe_load(BASE_YAML)
    raw["expense_ratio"] = 0.005
    raw["omy"] = {
        "contribution_amount": 100,
        "equity_weight": 0.6,
        "bond_weight": 0.4,
        "original_initial_wealth": 1000,
        "duration_months": 12,
    }
    raw["cohorts"]["cohort_horizon_years"] = 10
    del raw["allocation_policy"]["equity_allocation"]
    raw["allocation_policy"]["configurations"] = [{"equity_allocation": 0.6}]
    raw["withdrawal_policy"]["frequency"] = "monthly"
    raw["dataset"]["historical_data_cutoff"] = "2016-06"
    text = yaml.safe_dump(raw, sort_keys=False)

    dto = StudyService().parse_yaml_text(text)
    canonical = StudyService().config_dto_to_canonical_dict(dto)

    assert canonical == raw


@pytest.mark.parametrize(
    ("dto_field", "config_field", "value"),
    [
        ("name", "name", "Changed Name"),
        ("description", "description", "Changed Description"),
        ("version", "version", "2.0"),
        (
            "allocation_policy_values",
            "allocation_policy_values",
            [0.0, 1.0],
        ),
        (
            "withdrawal_policy_values",
            "withdrawal_policy_values",
            [0.05],
        ),
        ("horizon_years", "horizon_years", [40]),
        (
            "final_value_target_values",
            "final_value_target_values",
            [200000.0],
        ),
    ],
)
def test_editable_fields_change_only_their_study_configuration_field(
    dto_field: str, config_field: str, value: Any
) -> None:
    service = StudyService()
    original = StudyConfiguration.from_mapping(yaml.safe_load(BASE_YAML))
    dto = service.parse_yaml_text(BASE_YAML)
    edited = dto.model_copy(update={dto_field: value})

    actual = StudyConfiguration.from_mapping(service.config_dto_to_canonical_dict(edited))
    if isinstance(value, list):
        if config_field in (
            "allocation_policy_values",
            "withdrawal_policy_values",
            "final_value_target_values",
        ):
            expected_value: Any = tuple(Decimal(str(item)) for item in value)
        else:
            expected_value = tuple(value)
    else:
        expected_value = value

    assert actual == replace(original, **{config_field: expected_value})


def test_metadata_can_be_added_to_a_study_without_it() -> None:
    raw = yaml.safe_load(BASE_YAML)
    del raw["metadata"]
    service = StudyService()
    dto = service.parse_yaml_text(yaml.safe_dump(raw)).model_copy(update={"name": "New"})

    assert service.config_dto_to_canonical_dict(dto) == {**raw, "metadata": {"name": "New"}}


def test_editing_one_list_leaves_an_aliased_list_alone() -> None:
    raw = yaml.safe_load(BASE_YAML)
    shared = [0.04]
    raw["allocation_policy"]["equity_allocation"] = shared
    raw["withdrawal_policy"]["withdrawal_rate"] = shared
    service = StudyService()
    dto = service.parse_yaml_text(yaml.safe_dump(raw)).model_copy(
        update={"allocation_policy_values": [0.7]}
    )

    canonical = service.config_dto_to_canonical_dict(dto)

    assert canonical["allocation_policy"]["equity_allocation"] == [0.7]
    assert canonical["withdrawal_policy"]["withdrawal_rate"] == [0.04]


def test_a_constant_weight_for_a_glidepath_study_is_refused() -> None:
    """The form cannot edit the parameters of a glidepath."""
    raw = yaml.safe_load(BASE_YAML)
    raw["allocation_policy"] = {
        "type": "GlidepathAllocationPolicy",
        "start_equity": [0.3],
        "end_equity": [0.8],
        "slope": [0.1],
        "mode": ["linear"],
    }
    service = StudyService()
    dto = service.parse_yaml_text(yaml.safe_dump(raw))

    for update in (
        {"allocation_policy_values": [0.7]},
        {
            "allocation_policy_type": "ConstantAllocationPolicy",
            "allocation_policy_values": [0.6],
        },
    ):
        with pytest.raises(ValueError, match="allocation_policy_values"):
            service.config_dto_to_canonical_dict(dto.model_copy(update=update))


def test_removing_targets_removes_the_canonical_target() -> None:
    service = StudyService()
    dto = service.parse_yaml_text(BASE_YAML).model_copy(
        update={"final_value_target_values": None}
    )

    canonical = service.config_dto_to_canonical_dict(dto)

    assert "final_value_target" not in canonical
    assert StudyConfiguration.from_mapping(canonical).final_value_target_values is None


def test_withdrawal_policy_type_edit_changes_only_the_policy_type() -> None:
    service = StudyService()
    original = StudyConfiguration.from_mapping(yaml.safe_load(BASE_YAML))
    dto = service.parse_yaml_text(BASE_YAML).model_copy(
        update={"withdrawal_policy_type": "ConstantWithdrawalPolicy"}
    )

    actual = StudyConfiguration.from_mapping(service.config_dto_to_canonical_dict(dto))

    assert actual == replace(
        original, withdrawal_policy_type="ConstantWithdrawalPolicy"
    )


@pytest.mark.parametrize(
    ("allocation_fields", "edited_field"),
    [
        (
            {
                "start_equity": [0.3],
                "end_equity": [0.8],
                "slope": [0.1],
                "mode": ["linear"],
            },
            "allocation_policy_values",
        ),
        ({"configurations": [{"equity_allocation": 0.6}]}, "allocation_policy_values"),
        ({"allocations": {"stocks": 0.6, "bonds": 0.4}}, "allocation_policy_values"),
        (
            {
                "start_equity": [0.3],
                "end_equity": [0.8],
                "slope": [0.1],
                "mode": ["linear"],
            },
            "allocation_policy_type",
        ),
        ({"configurations": [{"equity_allocation": 0.6}]}, "allocation_policy_type"),
        ({"allocations": {"stocks": 0.6, "bonds": 0.4}}, "allocation_policy_type"),
    ],
)
def test_allocation_edits_without_equity_allocation_cannot_be_edited(
    allocation_fields: dict[str, Any], edited_field: str
) -> None:
    raw = yaml.safe_load(BASE_YAML)
    del raw["allocation_policy"]["equity_allocation"]
    raw["allocation_policy"].update(allocation_fields)
    if "start_equity" in allocation_fields:
        raw["allocation_policy"]["type"] = "GlidepathAllocationPolicy"
    service = StudyService()
    dto = service.parse_yaml_text(yaml.safe_dump(raw, sort_keys=False))
    update = (
        {"allocation_policy_values": [0.1, 0.9]}
        if edited_field == "allocation_policy_values"
        else {
            "allocation_policy_type": (
                "ConstantAllocationPolicy"
                if dto.allocation_policy_type != "ConstantAllocationPolicy"
                else "GlidepathAllocationPolicy"
            )
        }
    )
    edited = dto.model_copy(update=update)

    with pytest.raises(ValueError, match=edited_field):
        service.config_dto_to_canonical_dict(edited)


@pytest.mark.parametrize(
    ("field", "value", "error_field"),
    [
        ("withdrawal_policy_values", [0.05], "withdrawal_policy_values"),
        ("final_value_target_values", [300000.0], "final_value_target_values"),
    ],
)
def test_experiment_settings_refuse_rate_and_target_edits(
    field: str, value: Any, error_field: str
) -> None:
    raw = yaml.safe_load(BASE_YAML)
    del raw["withdrawal_policy"]["withdrawal_rate"]
    del raw["final_value_target"]
    raw["experiments"] = [
        {
            "id": "baseline",
            "withdrawal_rate": 0.04,
            "final_value_target": 100000,
        }
    ]
    service = StudyService()
    dto = service.parse_yaml_text(yaml.safe_dump(raw, sort_keys=False))
    assert service.config_dto_to_canonical_dict(dto) == raw
    edited = dto.model_copy(update={field: value})

    with pytest.raises(ValueError, match=error_field):
        service.config_dto_to_canonical_dict(edited)


def test_unknown_dto_field_is_rejected() -> None:
    with pytest.raises(ValueError):
        StudyConfigDTO.model_validate(
            {
                "name": "Unknown field",
                "unexpected_setting": True,
            }
        )


def test_editing_one_value_keeps_the_precision_of_the_others() -> None:
    raw = yaml.safe_load(BASE_YAML)
    precise = "0.333333333333333333"
    raw["allocation_policy"]["equity_allocation"] = [precise, 0.5]
    raw["withdrawal_policy"]["withdrawal_rate"] = [precise, 0.5]
    raw["final_value_target"] = [precise, 0.5]
    service = StudyService()
    values = [float(precise), 0.6]
    dto = service.parse_yaml_text(yaml.safe_dump(raw)).model_copy(
        update={
            "allocation_policy_values": values,
            "withdrawal_policy_values": values,
            "final_value_target_values": values,
        }
    )

    config = StudyConfiguration.from_mapping(service.config_dto_to_canonical_dict(dto))

    expected = (Decimal(precise), Decimal("0.6"))
    assert config.allocation_policy_values == expected
    assert config.withdrawal_policy_values == expected
    assert config.final_value_target_values == expected


def test_settings_not_in_the_form_are_listed() -> None:
    raw = yaml.safe_load(BASE_YAML)
    assert yaml.safe_load(_settings_not_in_form(raw) or "") == {
        "dataset": {"identifier": "sample"}
    }
    raw["expense_ratio"] = 0.005
    raw["cohorts"]["cohort_horizon_years"] = 60

    assert yaml.safe_load(_settings_not_in_form(raw) or "") == {
        "dataset": {"identifier": "sample"},
        "cohorts": {"cohort_horizon_years": 60},
        "expense_ratio": 0.005,
    }
    del raw["dataset"], raw["expense_ratio"], raw["cohorts"]["cohort_horizon_years"]
    assert _settings_not_in_form(raw) is None
