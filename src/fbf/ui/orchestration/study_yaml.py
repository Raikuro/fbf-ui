"""Convert an fbf-api study definition into reproducible study YAML."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import yaml


def _number(value: Any) -> Any:
    """Convert an exactly representable decimal string to a YAML number."""
    if isinstance(value, list):
        return [_number(item) for item in value]
    if isinstance(value, dict):
        return {key: _number(item) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    try:
        decimal = Decimal(value)
        integer = int(decimal)
        if Decimal(integer) == decimal:
            return integer
        floating = float(decimal)
        if Decimal(str(floating)) == decimal:
            return floating
    except (InvalidOperation, OverflowError, ValueError):
        return value
    return value


# Core leaves these settings out of a definition that has none of them.
OPTIONAL_SETTINGS: dict[str, Any] = {"loans": [], "debt_ltv_is_failure": True}


def _present(target: dict[str, Any], key: str, value: Any) -> None:
    if value is not None:
        target[key] = value


def study_yaml(definition: dict[str, Any]) -> str:
    """Return the study YAML of a definition of fbf-api.

    It is the inverse of ``StudyConfiguration.from_mapping``. The caller compares the hashes,
    because Core can have settings that this function does not know.
    """
    config = OPTIONAL_SETTINGS | definition["config"]
    yaml_config: dict[str, Any] = {
        "metadata": {
            "name": config["name"],
            "description": config["description"],
            "version": config["version"],
        }
    }

    projection = config["projection_config"]
    if projection is not None:
        dataset: dict[str, Any] = {}
        _present(dataset, "historical_data_cutoff", projection["historical_data_cutoff"])
        projection_yaml: dict[str, Any] = {}
        _present(projection_yaml, "end_date", projection["end_date"])
        projection_yaml["phase_months"] = projection["phase_months"]
        projection_yaml["equity"] = {
            "annual_real_return": _number(projection["equity_annual"]),
            "annual_real_return_after": _number(projection["equity_annual_after"]),
        }
        projection_yaml["bonds"] = {
            "annual_real_return": _number(projection["bond_annual"]),
            "annual_real_return_after": _number(projection["bond_annual_after"]),
        }
        inflation = projection["inflation"]
        projection_yaml["inflation"] = {
            "mode": inflation["mode"],
            "annual_rate": _number(inflation["annual_rate"]),
        }
        ffr_data = projection["ffr"]
        ffr: dict[str, Any] = {"policy": ffr_data["mode"]}
        _present(ffr, "constant_rate", _number(ffr_data["constant_rate"]))
        projection_yaml["ffr"] = ffr
        dataset["projection"] = projection_yaml
        yaml_config["dataset"] = dataset

    cohorts: dict[str, Any] = {"horizon_years": config["horizon_years"]}
    _present(cohorts, "cohort_horizon_years", config["cohort_horizon_years"])
    _present(cohorts, "start_date", config["cohort_start_date"])
    _present(cohorts, "end_date", config["cohort_end_date"])
    yaml_config["cohorts"] = cohorts

    allocation: dict[str, Any] = {"type": config["allocation_policy_type"]}
    if config["allocation_policy_values"]:
        allocation["equity_allocation"] = _number(config["allocation_policy_values"])
    if config["allocation_weights"] is not None:
        allocation["allocations"] = {
            key: _number(value) for key, value in config["allocation_weights"]
        }
    for key, field_name in (
        ("start_equity", "glidepath_start_values"),
        ("end_equity", "glidepath_end_values"),
        ("slope", "glidepath_slope_values"),
    ):
        _present(allocation, key, _number(config[field_name]))
    _present(allocation, "mode", config["glidepath_mode_values"])
    _present(allocation, "configurations", config["explicit_configurations"])
    yaml_config["allocation_policy"] = allocation

    withdrawal: dict[str, Any] = {"type": config["withdrawal_policy_type"]}
    frequency = config["withdrawal_frequency"]
    if frequency != "monthly":
        withdrawal["frequency"] = frequency
    _present(
        withdrawal,
        "withdrawal_rate",
        _number(config["withdrawal_policy_values"])
        if config["experiments"] is None
        else None,
    )
    yaml_config["withdrawal_policy"] = withdrawal

    if config["experiments"] is not None:
        yaml_config["experiments"] = [
            {
                "id": item["id"],
                "withdrawal_rate": _number(item["withdrawal_rate"]),
                "final_value_target": _number(item["final_value_target"]),
            }
            for item in config["experiments"]
        ]
    _present(
        yaml_config,
        "final_value_target",
        _number(config["final_value_target_values"]),
    )
    _present(yaml_config, "expense_ratio", _number(config["expense_ratio"]))

    if config["omy_contribution_amount"] is not None:
        yaml_config["omy"] = {
            "contribution_amount": _number(config["omy_contribution_amount"]),
            "equity_weight": _number(config["omy_equity_weight"]),
            "bond_weight": _number(config["omy_bond_weight"]),
            "original_initial_wealth": _number(
                config["omy_original_initial_wealth"]
            ),
            "duration_months": config["omy_duration_months"],
        }
    if config["social_security_monthly_amount"] is not None:
        yaml_config["social_security"] = {
            "monthly_amount": _number(config["social_security_monthly_amount"]),
            "start_year": config["social_security_start_year"],
        }

    debt: dict[str, Any] = {}
    for key in ("interest_rate", "borrow_pct", "drawdown_threshold"):
        values = config[f"debt_{key}_values"]
        _present(debt, key, _number(config[f"debt_{key}"] if values is None else values))
    for key in ("ltv_limit", "loan_draw_rate"):
        _present(debt, key, _number(config[f"debt_{key}"]))
    for key, default in (
        ("ltv_enforcement", True),
        ("ltv_is_failure", True),
        ("repays", True),
        ("interest_rate_is_real", False),
    ):
        if config[f"debt_{key}"] != default:
            debt[key] = not default
    on_track = config["debt_on_track"]
    if on_track is not None:
        debt["on_track"] = {
            key: _number(value) for key, value in on_track.items()
        }
    if config["ffr_spread"] is not None:
        debt["variable_rate"] = {
            "reference": "federal_funds",
            "spread": _number(config["ffr_spread"]),
        }
        _present(
            debt["variable_rate"],
            "inflation_adjustment",
            _number(config["ffr_inflation_adjustment"]),
        )
    if debt:
        yaml_config["debt"] = debt
    if config["loans"]:
        yaml_config["loans"] = [
            {key: _number(value) for key, value in loan.items() if value is not None}
            for loan in config["loans"]
        ]

    return yaml.safe_dump(yaml_config, sort_keys=False, allow_unicode=True)
