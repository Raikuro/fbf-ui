"""Study configuration, parsing, and validation orchestration service."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from fbf.core.domain.model.money import Currency, Money
from fbf.core.study.builder import StudyConfiguration, build_study_plan
from pydantic import BaseModel, ConfigDict, Field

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


def _parse_yaml_mapping(raw_text: str) -> dict[str, Any]:
    """Parse YAML text and require a mapping at the document root."""
    import yaml

    if not raw_text or not raw_text.strip():
        raise ValueError("YAML content must not be empty.")
    raw_data = yaml.safe_load(raw_text)
    if not isinstance(raw_data, dict):
        raise ValueError("Expected YAML mapping at document root.")
    return raw_data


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
    import yaml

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


class DataDirRequiredError(ValueError):
    """Raised when an operational dataset directory is missing or empty."""


class DataDirNotFoundError(FileNotFoundError):
    """Raised when an operational dataset directory does not exist."""


class DataDirNotDirectoryError(NotADirectoryError):
    """Raised when an operational dataset path is not a directory."""


class StudyConfigDTO(BaseModel):
    """Decoupled DTO representing canonical StudyConfiguration for the UI API."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Unnamed Study")
    description: str = Field(default="")
    version: str = Field(default="")
    data_dir: str | None = Field(
        default=None,
        description=(
            "Operational dataset directory. Constrained to the workspace root. "
            "Excluded from generated study YAML."
        ),
    )
    dataset_identifier: str | None = Field(
        default=None,
        description=(
            "Deprecated legacy dataset label. Display-only; never used to resolve data."
        ),
    )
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
    data_dir: str
    dataset_identifier: str | None
    allocation_policy_type: str
    allocation_values: list[float]
    withdrawal_policy_type: str
    withdrawal_values: list[float]
    horizon_years: list[int]
    final_value_target_values: list[float] | None = None
    num_cohorts: int
    num_parameter_configs: int
    total_simulation_units: int
    cohort_date_start: str
    cohort_date_end: str
    parameter_axes: list[ParameterAxisDTO]
    experiment_horizon_months: int
    initial_wealth: str
    other_settings: str | None = Field(
        default=None, description="YAML of the settings that the form does not show."
    )


def study_configuration_to_dto(
    config: StudyConfiguration,
    dataset_identifier: str | None = None,
) -> StudyConfigDTO:
    """Convert canonical fbf-core StudyConfiguration into StudyConfigDTO."""
    targets = (
        [float(v) for v in config.final_value_target_values]
        if config.final_value_target_values is not None
        else None
    )
    return StudyConfigDTO(
        name=config.name,
        description=config.description,
        version=config.version,
        dataset_identifier=dataset_identifier,
        allocation_policy_type=config.allocation_policy_type,
        allocation_policy_values=[float(v) for v in config.allocation_policy_values],
        withdrawal_policy_type=config.withdrawal_policy_type,
        withdrawal_policy_values=[float(v) for v in config.withdrawal_policy_values],
        horizon_years=list(config.horizon_years),
        final_value_target_values=targets,
    )


class StudyService:
    """Orchestrates study parsing, DTO adaptation, and plan validation."""

    MAX_UPLOAD_BYTES: int = 2 * 1024 * 1024  # 2 MB limit

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._workspace_root = (workspace_root or Path.cwd()).resolve()

    @property
    def workspace_root(self) -> Path:
        """Return resolved allowed workspace root path."""
        return self._workspace_root

    def parse_yaml_text(self, raw_text: str) -> StudyConfigDTO:
        """Parse raw YAML text payload into StudyConfigDTO via Core."""
        raw_data = _parse_yaml_mapping(raw_text)
        config = StudyConfiguration.from_yaml(raw_data)
        dto = study_configuration_to_dto(
            config, dataset_identifier=_extract_legacy_dataset_identifier(raw_data)
        )
        return dto.model_copy(update={"source_yaml": raw_text})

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

    def parse_server_file(self, target_path: str | Path) -> StudyConfigDTO:
        """Parse a server filesystem file into StudyConfigDTO following workspace path security."""
        resolved = self.resolve_permitted_path(target_path)

        if not resolved.exists():
            raise FileNotFoundError(f"File not found at path: {resolved.name}")
        if resolved.is_dir():
            raise IsADirectoryError(f"Requested path is a directory: {resolved.name}")

        return self.parse_yaml_text(resolved.read_text(encoding="utf-8"))

    def resolve_data_dir(self, data_dir: str | None) -> Path:
        """Resolve and validate the operational dataset directory.

        Dataset directories are server filesystem references. They use the same
        workspace boundary as study YAML paths, must exist, and must be directories.
        """
        if data_dir is None or not data_dir.strip():
            raise DataDirRequiredError("Dataset directory is required.")

        resolved = self.resolve_permitted_path(data_dir)
        if not resolved.exists():
            raise DataDirNotFoundError(
                f"Dataset directory not found: {resolved}"
            )
        if not resolved.is_dir():
            raise DataDirNotDirectoryError(
                f"Dataset path is not a directory: {resolved}"
            )
        return resolved

    def validate_configuration(
        self, raw_config: dict[str, Any], data_dir: str | None = None
    ) -> ValidationResultDTO:
        """Validate raw dictionary config by attempting to build a study plan."""
        try:
            resolved_data_dir = self.resolve_data_dir(data_dir)
            config = StudyConfiguration.from_yaml(raw_config)
            initial_wealth = Money(Decimal("1000000.00"), Currency.EUR)
            built_study = build_study_plan(
                config, data_dir=str(resolved_data_dir), initial_wealth=initial_wealth
            )
            return ValidationResultDTO(
                is_valid=True,
                unit_count=len(built_study.plan.units),
                errors=[],
            )
        except Exception as err:
            return ValidationResultDTO(
                is_valid=False,
                unit_count=0,
                errors=[str(err)],
            )

    def config_dto_to_canonical_dict(self, config_dto: StudyConfigDTO) -> dict[str, Any]:
        """Convert StudyConfigDTO to Core config while retaining unedited source settings."""
        if config_dto.source_yaml is None:
            return self._new_canonical_dict(config_dto)

        source = _parse_yaml_mapping(config_dto.source_yaml)
        baseline_config = StudyConfiguration.from_yaml(source)
        baseline = study_configuration_to_dto(
            baseline_config,
            dataset_identifier=_extract_legacy_dataset_identifier(source),
        )
        canonical = dict(source)

        self._apply_metadata_edits(canonical, config_dto, baseline)
        self._apply_allocation_edits(canonical, config_dto, baseline)
        self._apply_withdrawal_edits(canonical, config_dto, baseline)
        self._apply_cohort_edits(canonical, config_dto, baseline)
        self._apply_target_edits(canonical, config_dto, baseline)

        result_config = StudyConfiguration.from_yaml(canonical)
        result = study_configuration_to_dto(
            result_config,
            dataset_identifier=_extract_legacy_dataset_identifier(canonical),
        )
        mismatches = [
            field
            for field in _FORM_FIELDS
            if getattr(result, field) != getattr(config_dto, field)
        ]
        if mismatches:
            raise ValueError(
                "The form cannot edit fields that Core does not preserve: "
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

    def export_yaml(self, config_dto: StudyConfigDTO) -> str:
        """Export a validated canonical study configuration as YAML text."""
        import yaml

        canonical = self.config_dto_to_canonical_dict(config_dto)
        StudyConfiguration.from_yaml(canonical)
        return yaml.safe_dump(canonical, sort_keys=False, allow_unicode=True)

    def validate_config_dto(
        self, config_dto: StudyConfigDTO, data_dir: str | None = None
    ) -> ValidationResultDTO:
        """Validate StudyConfigDTO fields using Core validation."""
        try:
            canonical = self.config_dto_to_canonical_dict(config_dto)
        except Exception as err:
            return ValidationResultDTO(is_valid=False, errors=[str(err)])
        effective_data_dir = data_dir if data_dir is not None else config_dto.data_dir
        return self.validate_configuration(canonical, effective_data_dir)

    def preview_study_plan(
        self, config_dto: StudyConfigDTO, data_dir: str | None = None
    ) -> StudyPlanPreviewDTO:
        """Build study plan and return detailed preview information."""
        effective_data_dir = data_dir if data_dir is not None else config_dto.data_dir
        resolved_data_dir = self.resolve_data_dir(effective_data_dir)
        canonical = self.config_dto_to_canonical_dict(config_dto)
        config = StudyConfiguration.from_yaml(canonical)
        initial_wealth = Money(Decimal("1000000.00"), Currency.EUR)
        built_study = build_study_plan(
            config,
            data_dir=str(resolved_data_dir),
            initial_wealth=initial_wealth,
        )

        parameter_axes = [
            ParameterAxisDTO(
                name="equity_allocation",
                values=[float(v) for v in config.allocation_policy_values],
            ),
            ParameterAxisDTO(
                name="withdrawal_rate",
                values=[float(v) for v in config.withdrawal_policy_values],
            ),
            ParameterAxisDTO(
                name="horizon_years",
                values=[float(v) for v in config.horizon_years],
            ),
        ]
        if config.final_value_target_values is not None:
            parameter_axes.append(
                ParameterAxisDTO(
                    name="final_value_target",
                    values=[float(v) for v in config.final_value_target_values],
                )
            )

        return StudyPlanPreviewDTO(
            study_name=built_study.experiment_definition.name,
            description=built_study.experiment_definition.description,
            version=config_dto.version,
            data_dir=str(resolved_data_dir),
            dataset_identifier=config_dto.dataset_identifier,
            allocation_policy_type=config_dto.allocation_policy_type,
            allocation_values=config_dto.allocation_policy_values,
            withdrawal_policy_type=config_dto.withdrawal_policy_type,
            withdrawal_values=config_dto.withdrawal_policy_values,
            horizon_years=config_dto.horizon_years,
            final_value_target_values=config_dto.final_value_target_values,
            num_cohorts=len(built_study.cohorts),
            num_parameter_configs=len(built_study.param_configs),
            total_simulation_units=len(built_study.plan.units),
            cohort_date_start=built_study.cohorts[0].start_date.isoformat(),
            cohort_date_end=built_study.cohorts[-1].start_date.isoformat(),
            parameter_axes=parameter_axes,
            experiment_horizon_months=built_study.experiment_definition.horizon_months,
            initial_wealth=str(built_study.experiment_definition.initial_wealth.amount),
            other_settings=_settings_not_in_form(canonical),
        )



def _extract_legacy_dataset_identifier(raw_data: dict[str, Any]) -> str | None:
    """Return a legacy ``dataset.identifier`` label for display, if present."""
    dataset_block = raw_data.get("dataset")
    if not isinstance(dataset_block, dict):
        return None
    identifier = dataset_block.get("identifier")
    return identifier if isinstance(identifier, str) and identifier else None
