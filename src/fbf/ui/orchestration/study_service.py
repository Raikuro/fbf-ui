"""Study configuration, parsing, and validation orchestration service."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from fbf.ui.orchestration.api_client import ApiClient, ServiceError
from fbf.ui.orchestration.study_file import (
    DEFAULT_INITIAL_WEALTH,
    STUDY_ERRORS,
    define,
    load_yaml,
    send_files,
)

_FORM_FIELDS = (
    "name",
    "description",
    "version",
    "allocation_policy_type",
    "allocation_policy_values",
    "withdrawal_policy_type",
    "withdrawal_policy_values",
    "horizon_years",
    "final_value_target_values",
)


def _keep_source_values(
    source: list[Any], baseline: list[float], submitted: list[float]
) -> list[Any]:
    """Return the submitted values, keeping the source text of the unchanged ones.

    A quoted number in the YAML can have more digits than a float.
    """
    originals = dict(zip(baseline, source, strict=True))
    return [originals.get(value, value) for value in submitted]


def _settings_not_in_form(canonical: dict[str, Any]) -> str | None:
    """Return as YAML the settings that the study form does not show, if any."""
    shown = {
        "metadata": {"name", "description", "version"},
        "allocation_policy": {"type", "equity_allocation"},
        "withdrawal_policy": {"type", "withdrawal_rate"},
        "cohorts": {"horizon_years"},
    }
    other: dict[str, Any] = {}
    for section, value in canonical.items():
        if section == "final_value_target":
            continue
        if section in shown and isinstance(value, dict):
            value = {k: v for k, v in value.items() if k not in shown[section]}
            if not value:
                continue
        other[section] = value
    return yaml.safe_dump(other, sort_keys=False, allow_unicode=True) if other else None


class PathForbiddenError(Exception):
    """Raised when a requested path is outside the allowed workspace root."""


class StudyConfigDTO(BaseModel):
    """Decoupled DTO representing canonical StudyConfiguration for the UI API."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Unnamed Study")
    description: str = Field(default="")
    version: str = Field(default="")
    allocation_policy_type: str = Field(default="")
    allocation_policy_values: list[float] = Field(default_factory=list)
    withdrawal_policy_type: str = Field(default="")
    withdrawal_policy_values: list[float] = Field(default_factory=list)
    horizon_years: list[int] = Field(default_factory=list)
    final_value_target_values: list[float] | None = None
    source_yaml: str | None = None


class ValidationResultDTO(BaseModel):
    """DTO capturing study plan validation outcomes."""

    is_valid: bool
    unit_count: int = 0
    errors: list[str] = Field(default_factory=list)


class ParameterAxisDTO(BaseModel):
    """DTO representing a single parameter axis in the study plan."""

    name: str
    values: list[float]


class StudyPlanPreviewDTO(BaseModel):
    """DTO providing a detailed preview of the study plan workload."""

    study_name: str
    description: str
    version: str
    allocation_policy_type: str
    allocation_values: list[float]
    withdrawal_policy_type: str
    withdrawal_values: list[float]
    horizon_years: list[int]
    final_value_target_values: list[float] | None = None
    num_parameter_configs: int
    total_simulation_units: int
    batches: int
    workers: int
    worker_bytes: int
    memory_bytes: int
    parameter_axes: list[ParameterAxisDTO]
    initial_wealth: str
    other_settings: str | None = Field(
        default=None, description="YAML of the settings that the form does not show."
    )


def _numbers(values: list[str] | None) -> list[float]:
    return [float(value) for value in values or ()]


def _withdrawal_rates(study: dict[str, Any]) -> list[float]:
    """Return the rates of the study. With experiments, each has its own."""
    if "experiments" not in study:
        return _numbers(study["withdrawal_policy"].get("withdrawal_rate"))
    rates = dict.fromkeys(Decimal(item["withdrawal_rate"]) for item in study["experiments"])
    return [float(rate) for rate in rates]


def _study_dto(study: dict[str, Any]) -> StudyConfigDTO:
    """Make the DTO from the study as the service gives it, with decimals as texts."""
    targets = study.get("final_value_target")
    return StudyConfigDTO(
        name=study["metadata"]["name"],
        description=study["metadata"]["description"],
        version=study["metadata"]["version"],
        allocation_policy_type=study["allocation_policy"]["type"],
        allocation_policy_values=_numbers(study["allocation_policy"].get("equity_allocation")),
        withdrawal_policy_type=study["withdrawal_policy"]["type"],
        withdrawal_policy_values=_withdrawal_rates(study),
        horizon_years=study["cohorts"]["horizon_years"],
        final_value_target_values=None if targets is None else _numbers(targets),
    )


class StudyService:
    """Orchestrates study parsing, DTO adaptation, and plan validation."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._workspace_root = (workspace_root or Path.cwd()).resolve()

    @property
    def workspace_root(self) -> Path:
        """Return resolved allowed workspace root path."""
        return self._workspace_root

    def parse_yaml_text(self, raw_text: str, client: ApiClient) -> StudyConfigDTO:
        """Parse raw YAML text payload into StudyConfigDTO, as the service reads it."""
        return self._parse_yaml_text(raw_text, client, self._workspace_root)

    def _parse_yaml_text(
        self, raw_text: str, client: ApiClient, data_directory: Path
    ) -> StudyConfigDTO:
        study = load_yaml(raw_text)
        sent = send_files(
            client,
            study,
            lambda name: self._read_permitted_file(data_directory, name),
        )
        dto = _study_dto(define(client, sent)["study"])
        source = raw_text
        dataset = study.get("dataset")
        files = dataset.get("files") if isinstance(dataset, dict) else None
        if isinstance(files, dict) and files:
            source = yaml.safe_dump(sent, sort_keys=False, allow_unicode=True)
        return dto.model_copy(update={"source_yaml": source})

    def _read_permitted_file(self, directory: Path, name: str) -> bytes:
        """Read a study data file only after resolving it inside the workspace."""
        path = Path(name)
        target = path if path.is_absolute() else directory / path
        try:
            resolved = self.resolve_permitted_path(target)
        except PathForbiddenError as error:
            raise PathForbiddenError(f"dataset.files: {name}: {error}") from error
        if not resolved.exists():
            raise FileNotFoundError
        if resolved.is_dir():
            raise IsADirectoryError
        return resolved.read_bytes()

    def resolve_permitted_path(self, target_path: str | Path) -> Path:
        """Resolve target path and verify it stays within allowed workspace root."""
        path_obj = Path(target_path)
        if not path_obj.is_absolute():
            resolved = (self._workspace_root / path_obj).resolve()
        else:
            resolved = path_obj.resolve()

        try:
            resolved.relative_to(self._workspace_root)
        except ValueError:
            raise PathForbiddenError(
                "Access denied: path is outside permitted workspace root."
            ) from None

        return resolved

    def parse_server_file(self, target_path: str | Path, client: ApiClient) -> StudyConfigDTO:
        """Parse a server filesystem file into StudyConfigDTO following workspace path security."""
        resolved = self.resolve_permitted_path(target_path)

        if not resolved.exists():
            raise FileNotFoundError(f"File not found at path: {resolved.name}")
        if resolved.is_dir():
            raise IsADirectoryError(f"Requested path is a directory: {resolved.name}")

        return self._parse_yaml_text(
            resolved.read_text(encoding="utf-8"), client, resolved.parent
        )

    def config_dto_to_canonical_dict(
        self, config_dto: StudyConfigDTO, client: ApiClient
    ) -> dict[str, Any]:
        """Convert StudyConfigDTO to a study mapping, retaining unedited source settings."""
        if config_dto.source_yaml is None:
            return self._new_canonical_dict(config_dto)

        source = load_yaml(config_dto.source_yaml)
        baseline = _study_dto(define(client, source)["study"])
        canonical = dict(source)

        self._apply_metadata_edits(canonical, config_dto, baseline)
        self._apply_allocation_edits(canonical, config_dto, baseline)
        self._apply_withdrawal_edits(canonical, config_dto, baseline)
        self._apply_cohort_edits(canonical, config_dto, baseline)
        self._apply_target_edits(canonical, config_dto, baseline)

        result = _study_dto(define(client, canonical)["study"])
        mismatches = [
            field
            for field in _FORM_FIELDS
            if getattr(result, field) != getattr(config_dto, field)
        ]
        if mismatches:
            raise ValueError(
                "The form cannot edit fields that the study does not preserve: "
                + ", ".join(mismatches)
            )
        return canonical

    @staticmethod
    def _new_canonical_dict(config_dto: StudyConfigDTO) -> dict[str, Any]:
        canonical: dict[str, Any] = {
            "metadata": {
                "name": config_dto.name,
                "description": config_dto.description,
                "version": config_dto.version,
            },
            "allocation_policy": {
                "type": config_dto.allocation_policy_type,
                "equity_allocation": config_dto.allocation_policy_values,
            },
            "withdrawal_policy": {
                "type": config_dto.withdrawal_policy_type,
                "withdrawal_rate": config_dto.withdrawal_policy_values,
            },
            "cohorts": {
                "horizon_years": config_dto.horizon_years,
            },
        }
        if config_dto.final_value_target_values is not None:
            canonical["final_value_target"] = config_dto.final_value_target_values
        return canonical

    @staticmethod
    def _apply_metadata_edits(
        canonical: dict[str, Any], submitted: StudyConfigDTO, baseline: StudyConfigDTO
    ) -> None:
        changes = {
            field: getattr(submitted, field)
            for field in ("name", "description", "version")
            if getattr(submitted, field) != getattr(baseline, field)
        }
        if changes:
            metadata = dict(canonical.get("metadata", {}))
            metadata.update(changes)
            canonical["metadata"] = metadata

    @staticmethod
    def _apply_allocation_edits(
        canonical: dict[str, Any], submitted: StudyConfigDTO, baseline: StudyConfigDTO
    ) -> None:
        policy = canonical["allocation_policy"]
        type_changed = (
            submitted.allocation_policy_type != baseline.allocation_policy_type
        )
        values_changed = (
            submitted.allocation_policy_values != baseline.allocation_policy_values
        )
        if not baseline.allocation_policy_values and (type_changed or values_changed):
            fields = []
            if type_changed:
                fields.append("allocation_policy_type")
            if values_changed:
                fields.append("allocation_policy_values")
            raise ValueError(
                f"{', '.join(fields)} cannot be edited by the form for this allocation policy."
            )

        changes: dict[str, Any] = {}
        if type_changed:
            changes["type"] = submitted.allocation_policy_type
        if values_changed:
            changes["equity_allocation"] = _keep_source_values(
                policy["equity_allocation"],
                baseline.allocation_policy_values,
                submitted.allocation_policy_values,
            )
        if changes:
            policy_copy = dict(policy)
            policy_copy.update(changes)
            canonical["allocation_policy"] = policy_copy

    @staticmethod
    def _apply_withdrawal_edits(
        canonical: dict[str, Any], submitted: StudyConfigDTO, baseline: StudyConfigDTO
    ) -> None:
        policy = canonical["withdrawal_policy"]
        type_changed = (
            submitted.withdrawal_policy_type != baseline.withdrawal_policy_type
        )
        values_changed = (
            submitted.withdrawal_policy_values != baseline.withdrawal_policy_values
        )
        if canonical.get("experiments") is not None and values_changed:
            raise ValueError(
                "withdrawal_policy_values cannot be edited by the form for studies "
                "with experiments."
            )
        changes: dict[str, Any] = {}
        if type_changed:
            changes["type"] = submitted.withdrawal_policy_type
        if values_changed:
            changes["withdrawal_rate"] = _keep_source_values(
                policy["withdrawal_rate"],
                baseline.withdrawal_policy_values,
                submitted.withdrawal_policy_values,
            )
        if changes:
            policy_copy = dict(policy)
            policy_copy.update(changes)
            canonical["withdrawal_policy"] = policy_copy

    @staticmethod
    def _apply_cohort_edits(
        canonical: dict[str, Any], submitted: StudyConfigDTO, baseline: StudyConfigDTO
    ) -> None:
        if submitted.horizon_years != baseline.horizon_years:
            cohorts = dict(canonical["cohorts"])
            cohorts["horizon_years"] = submitted.horizon_years
            canonical["cohorts"] = cohorts

    @staticmethod
    def _apply_target_edits(
        canonical: dict[str, Any], submitted: StudyConfigDTO, baseline: StudyConfigDTO
    ) -> None:
        if submitted.final_value_target_values == baseline.final_value_target_values:
            return
        if canonical.get("experiments") is not None:
            raise ValueError(
                "final_value_target_values cannot be edited by the form for studies "
                "with experiments."
            )
        if submitted.final_value_target_values is None:
            canonical.pop("final_value_target", None)
        else:
            canonical["final_value_target"] = _keep_source_values(
                canonical.get("final_value_target") or [],
                baseline.final_value_target_values or [],
                submitted.final_value_target_values,
            )

    def export_yaml(self, config_dto: StudyConfigDTO, client: ApiClient) -> str:
        """Export a study configuration that the service accepts as YAML text."""
        canonical = self.config_dto_to_canonical_dict(config_dto, client)
        define(client, canonical)
        return yaml.safe_dump(canonical, sort_keys=False, allow_unicode=True)

    def definition_text(
        self,
        config_dto: StudyConfigDTO,
        client: ApiClient,
        initial_wealth: Decimal = DEFAULT_INITIAL_WEALTH,
    ) -> str:
        """Return the definition text of the form, which the service makes."""
        canonical = self.config_dto_to_canonical_dict(config_dto, client)
        return define(client, canonical, initial_wealth)["definition"]

    def validate_config_dto(
        self, config_dto: StudyConfigDTO, client: ApiClient
    ) -> ValidationResultDTO:
        """Validate StudyConfigDTO fields by asking the service to estimate it."""
        try:
            text = self.definition_text(config_dto, client)
        except STUDY_ERRORS as err:
            return ValidationResultDTO(is_valid=False, errors=[str(err)])
        try:
            estimate = client.estimate(text)
        except ServiceError as err:
            if err.status in (400, 413, 422):
                return ValidationResultDTO(is_valid=False, errors=[err.message])
            raise
        return ValidationResultDTO(
            is_valid=True, unit_count=estimate["simulations"], errors=[]
        )

    def preview_study_plan(
        self, config_dto: StudyConfigDTO, client: ApiClient
    ) -> StudyPlanPreviewDTO:
        """Estimate the study and return detailed preview information."""
        canonical = self.config_dto_to_canonical_dict(config_dto, client)
        answer = define(client, canonical)
        study = _study_dto(answer["study"])
        estimate = client.estimate(answer["definition"])

        axes: dict[str, list[float] | list[int] | None] = {
            "equity_allocation": study.allocation_policy_values,
            "withdrawal_rate": study.withdrawal_policy_values,
            "horizon_years": study.horizon_years,
            "final_value_target": study.final_value_target_values,
        }
        parameter_axes = [
            ParameterAxisDTO(name=name, values=[float(value) for value in values])
            for name, values in axes.items()
            if values is not None
        ]

        return StudyPlanPreviewDTO(
            study_name=study.name,
            description=study.description,
            version=study.version,
            allocation_policy_type=config_dto.allocation_policy_type,
            allocation_values=config_dto.allocation_policy_values,
            withdrawal_policy_type=config_dto.withdrawal_policy_type,
            withdrawal_values=config_dto.withdrawal_policy_values,
            horizon_years=config_dto.horizon_years,
            final_value_target_values=config_dto.final_value_target_values,
            num_parameter_configs=answer["configurations"],
            total_simulation_units=estimate["simulations"],
            batches=estimate["batches"],
            workers=min(estimate["workers"], estimate["batches"]),
            worker_bytes=estimate["batch_bytes"],
            memory_bytes=min(estimate["workers"], estimate["batches"]) * estimate["batch_bytes"],
            parameter_axes=parameter_axes,
            initial_wealth=f"{DEFAULT_INITIAL_WEALTH:.2f}",
            other_settings=_settings_not_in_form(canonical),
        )
