"""Configuration comparisons over completed runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any, Literal
from uuid import UUID

from fastapi import status
from pydantic import BaseModel

from fbf.ui.errors import RequestError
from fbf.ui.orchestration import run_service
from fbf.ui.orchestration.api_client import ApiClient, OutcomeAnswer, RunAnswer
from fbf.ui.orchestration.run_service import (
    ResultsConfigurationDTO,
    find_configuration,
    initial_wealth,
)
from fbf.ui.orchestration.study_yaml import OPTIONAL_SETTINGS


@dataclass(frozen=True)
class Selection:
    """One selected configuration."""

    run: UUID
    index: int


class ComparedConfigurationDTO(BaseModel):
    """A selected configuration and its run name."""

    run_id: str
    study_name: str
    configuration: ResultsConfigurationDTO


class ParameterRowDTO(BaseModel):
    """One parameter that differs across selected configurations."""

    name: str
    values: list[int | bool | str | None]


class WarningDTO(BaseModel):
    """A warning about a difference between compared runs."""

    code: Literal[
        "data", "core_version", "initial_wealth", "settings", "start_months"
    ]
    message: str


class ComparisonDTO(BaseModel):
    """Summary of selected configurations and run differences."""

    currency: str
    configurations: list[ComparedConfigurationDTO]
    different_parameters: list[ParameterRowDTO]
    warnings: list[WarningDTO]


class StartMonthDTO(BaseModel):
    """A common start month and the selected cohort index for each configuration."""

    month: str
    cohort_indexes: list[int]


class FailurePairDTO(BaseModel):
    """Start months where one selected configuration fails and another survives."""

    failing: int
    surviving: int
    common: int
    start_months: list[str]


class StartMonthsDTO(BaseModel):
    """Common start months and pairwise failure differences."""

    start_months: list[StartMonthDTO]
    pairs: list[FailurePairDTO]
    warnings: list[WarningDTO]


class CurvePointDTO(BaseModel):
    """Success summary for one configuration on a curve."""

    x: float
    configuration_index: int
    simulations: int
    successes: int
    success_rate: float | None


class CurveLineDTO(BaseModel):
    """Curve points grouped by a parameter value."""

    value: int | bool | str | None
    points: list[CurvePointDTO]


class SuccessCurveDTO(BaseModel):
    """Success rate as a function of one parameter."""

    x_parameters: list[str]
    line_parameters: list[str]
    x: str | None
    line: str | None
    fixed: dict[str, int | bool | str]
    lines: list[CurveLineDTO]


def _invalid_selection(message: str) -> RequestError:
    return RequestError(status.HTTP_400_BAD_REQUEST, "INVALID_SELECTION", message)


def parse_selections(
    values: list[str] | None, *, minimum: int = 1
) -> list[Selection]:
    """Parse ordered run-and-configuration selections."""
    if values is None or not minimum <= len(values) <= 6:
        raise _invalid_selection(f"Select between {minimum} and 6 configurations.")

    selections: list[Selection] = []
    seen: set[tuple[UUID, int]] = set()
    for text in values:
        run_text, separator, index_text = text.partition(":")
        if (
            not separator
            or ":" in index_text
            or not index_text.isascii()
            or not index_text.isdigit()
            or len(index_text) > 9
        ):
            raise _invalid_selection(f"Invalid selection '{text[:80]}'.")
        try:
            run = UUID(run_text)
        except ValueError as err:
            raise _invalid_selection(f"Invalid selection '{text[:80]}'.") from err
        index = int(index_text)
        identity = (run, index)
        if identity in seen:
            raise _invalid_selection("A configuration cannot be selected twice.")
        seen.add(identity)
        selections.append(Selection(run=run, index=index))
    return selections


def comparison_key(
    value: int | bool | str | None,
) -> tuple[str, Decimal | bool | str | None]:
    """Return a stable key that compares numeric parameter values numerically."""
    if value is None:
        return ("missing", None)
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, int):
        return ("number", Decimal(value))
    try:
        number = Decimal(value)
    except InvalidOperation:
        return ("text", value)
    if number.is_finite():
        return ("number", number)
    return ("text", value)


def _parameter_names(
    configurations: list[ResultsConfigurationDTO],
) -> list[str]:
    names: list[str] = []
    for configuration in configurations:
        for name in configuration.parameters:
            if name not in names:
                names.append(name)
    return names


def _different_parameters(
    configurations: list[ResultsConfigurationDTO],
) -> list[ParameterRowDTO]:
    rows: list[ParameterRowDTO] = []
    for name in _parameter_names(configurations):
        values = [
            configuration.parameters.get(name) for configuration in configurations
        ]
        if len({comparison_key(value) for value in values}) > 1:
            rows.append(ParameterRowDTO(name=name, values=values))
    return rows


def _not_ready(run_id: UUID) -> RequestError:
    return RequestError(
        status.HTTP_409_CONFLICT,
        "RESULT_NOT_READY",
        f"Run {run_id} is not completed.",
    )


def _run_ids(selections: list[Selection]) -> list[UUID]:
    return list(dict.fromkeys(selection.run for selection in selections))


def _setting_key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _settings_differ(definitions: list[dict[str, Any]]) -> list[str]:
    # The debt settings are parameters of each configuration, so the table already shows them.
    excluded = {
        "debt_borrow_pct",
        "debt_drawdown_threshold",
        "debt_interest_rate",
        "debt_interest_rate_is_real",
        "debt_loan_draw_rate",
        "debt_ltv_enforcement",
        "debt_ltv_limit",
        "name",
        "description",
        "version",
        "horizon_years",
        "experiments",
        "explicit_configurations",
    }
    configs = [OPTIONAL_SETTINGS | definition["config"] for definition in definitions]
    names = set().union(*(config.keys() for config in configs))
    differing: list[str] = []
    for name in names:
        if (
            name in excluded
            or name.startswith("cohort_")
            or name.endswith("_values")
        ):
            continue
        values = [_setting_key(config.get(name)) for config in configs]
        if len(set(values)) > 1:
            differing.append(name)
    return sorted(differing)


def _comparison_warnings(
    runs: list[RunAnswer], definitions: list[dict[str, Any]]
) -> list[WarningDTO]:
    warnings: list[WarningDTO] = []
    if len({run["data_hash"] for run in runs}) > 1:
        warnings.append(WarningDTO(code="data", message="The runs use different data."))

    versions = list(dict.fromkeys(run["core_version"] for run in runs))
    if len(versions) > 1:
        warnings.append(
            WarningDTO(
                code="core_version",
                message=f"The runs use different Core versions: {', '.join(versions)}.",
            )
        )

    amounts = [initial_wealth(definition) for definition in definitions]
    if len(set(amounts)) > 1:
        amount_text = ", ".join(str(amount) for amount in amounts)
        warnings.append(
            WarningDTO(
                code="initial_wealth",
                message=f"The runs use different initial wealth amounts: {amount_text}.",
            )
        )

    settings = _settings_differ(definitions)
    if settings:
        warnings.append(
            WarningDTO(
                code="settings",
                message=f"The runs use different settings: {', '.join(settings)}.",
            )
        )
    return warnings


def compare(client: ApiClient, values: list[str] | None) -> ComparisonDTO:
    """Compare selected configurations and warn about run differences."""
    selections = parse_selections(values)
    run_ids = _run_ids(selections)
    runs = {run_id: client.run(run_id) for run_id in run_ids}
    results = {
        run_id: run_service.get_results(client, run_id) for run_id in run_ids
    }
    for run_id in run_ids:
        if runs[run_id]["state"] != "completed" or not results[run_id].complete:
            raise _not_ready(run_id)

    definitions = (
        [client.definition(run_id) for run_id in run_ids] if len(run_ids) > 1 else []
    )
    currencies = [results[run_id].currency for run_id in run_ids]
    first_currency = currencies[0]
    if any(currency != first_currency for currency in currencies[1:]):
        other_currency = next(
            currency for currency in currencies[1:] if currency != first_currency
        )
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "DIFFERENT_CURRENCIES",
            f"The runs use different currencies: {first_currency} and {other_currency}.",
        )

    selected: list[tuple[RunAnswer, ResultsConfigurationDTO]] = []
    for selection in selections:
        configuration = find_configuration(results[selection.run], selection.index)
        selected.append((runs[selection.run], configuration))
    configurations = [configuration for _, configuration in selected]
    assert first_currency is not None
    return ComparisonDTO(
        currency=first_currency,
        configurations=[
            ComparedConfigurationDTO(
                run_id=run["uuid"],
                study_name=run["study_name"],
                configuration=configuration,
            )
            for run, configuration in selected
        ],
        different_parameters=_different_parameters(configurations),
        warnings=_comparison_warnings(
            [runs[run_id] for run_id in run_ids], definitions
        ),
    )


def _outcome_not_found(index: int) -> RequestError:
    return RequestError(
        status.HTTP_404_NOT_FOUND,
        "CONFIGURATION_NOT_FOUND",
        f"Configuration {index} has no saved simulations.",
    )


def _month_outcomes(outcomes: list[OutcomeAnswer]) -> dict[str, tuple[int, bool]]:
    months: dict[str, tuple[int, bool]] = {}
    for outcome in outcomes:
        months.setdefault(
            outcome["cohort_date"][:7],
            (outcome["cohort_index"], outcome["success"]),
        )
    return months


def compare_start_months(
    client: ApiClient, values: list[str] | None
) -> StartMonthsDTO:
    """Compare common start months and pairwise failures."""
    selections = parse_selections(values, minimum=2)
    run_ids = _run_ids(selections)
    runs = {run_id: client.run(run_id) for run_id in run_ids}
    for run_id in run_ids:
        if runs[run_id]["state"] != "completed":
            raise _not_ready(run_id)

    by_selection: list[dict[str, tuple[int, bool]]] = []
    for selection in selections:
        outcomes = client.outcomes(selection.run, selection.index)
        if not outcomes:
            raise _outcome_not_found(selection.index)
        by_selection.append(_month_outcomes(outcomes))

    common_months = [
        month
        for month in by_selection[0]
        if all(month in configuration for configuration in by_selection[1:])
    ]
    start_months = [
        StartMonthDTO(
            month=month,
            cohort_indexes=[
                configuration[month][0] for configuration in by_selection
            ],
        )
        for month in common_months
    ]
    pairs = [
        FailurePairDTO(
            failing=failing,
            surviving=surviving,
            common=len(by_selection[failing].keys() & by_selection[surviving].keys()),
            start_months=[
                month
                for month in by_selection[failing]
                if month in by_selection[surviving]
                and not by_selection[failing][month][1]
                and by_selection[surviving][month][1]
            ],
        )
        for failing in range(len(selections))
        for surviving in range(len(selections))
        if failing != surviving
    ]
    warnings: list[WarningDTO] = []
    month_sets = [set(configuration) for configuration in by_selection]
    if any(months != month_sets[0] for months in month_sets[1:]):
        warnings.append(
            WarningDTO(
                code="start_months",
                message=(
                    "The configurations do not have the same start months; "
                    "only common ones are compared."
                ),
            )
        )
    return StartMonthsDTO(
        start_months=start_months,
        pairs=pairs,
        warnings=warnings,
    )


def _number(value: int | bool | str) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    try:
        number = Decimal(value)
        converted = float(number)
    except (InvalidOperation, OverflowError):
        return None
    if not number.is_finite() or not isfinite(converted):
        return None
    return number


def _line_sort_key(value: int | bool | str | None) -> tuple[int, Decimal | str]:
    if value is None:
        return (2, "")
    key = comparison_key(value)
    if key[0] == "number":
        number = key[1]
        assert isinstance(number, Decimal)
        return (0, number)
    return (1, str(value))


def success_curve(
    client: ApiClient,
    run_id: UUID,
    index: int,
    requested_x: str | None,
    requested_line: str | None,
) -> SuccessCurveDTO:
    """Build a success curve from one run's results summary."""
    results = run_service.get_results(client, run_id)
    if not results.complete:
        raise _not_ready(run_id)
    configurations = results.configurations
    base = find_configuration(results, index)
    varying = [row.name for row in _different_parameters(configurations)]
    x_parameters = [
        name
        for name in varying
        if all(
            _number(configuration.parameters[name]) is not None
            for configuration in configurations
            if name in configuration.parameters
        )
    ]
    if requested_x is None:
        selected_x = (
            "withdrawal_rate"
            if "withdrawal_rate" in x_parameters
            else x_parameters[0]
            if x_parameters
            else None
        )
    else:
        selected_x = requested_x
    if selected_x is not None and selected_x not in x_parameters:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PARAMETERS",
            "The x parameter must be a varying numeric parameter.",
        )
    if requested_line is None:
        selected_line = next((name for name in varying if name != selected_x), None)
    elif requested_line == "":
        selected_line = None
    else:
        selected_line = requested_line
    if selected_line is not None and selected_line not in varying:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PARAMETERS",
            "The line parameter must be a varying parameter.",
        )
    if selected_x is not None and selected_line == selected_x:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PARAMETERS",
            "The x and line parameters must be different.",
        )

    fixed = {
        name: base.parameters[name]
        for name in varying
        if name != selected_x
        and name != selected_line
        and name in base.parameters
    }
    if selected_x is None:
        return SuccessCurveDTO(
            x_parameters=x_parameters,
            line_parameters=varying,
            x=None,
            line=selected_line,
            fixed=fixed,
            lines=[],
        )

    names = _parameter_names(configurations)
    grouped: dict[
        tuple[str, Decimal | bool | str | None],
        tuple[int | bool | str | None, list[tuple[Decimal, CurvePointDTO]]],
    ] = {}
    for configuration in configurations:
        parameters = configuration.parameters
        matches_base = all(
            comparison_key(parameters.get(name))
            == comparison_key(base.parameters.get(name))
            for name in names
            if name != selected_x and name != selected_line
        )
        raw_x = parameters.get(selected_x)
        if not matches_base or raw_x is None:
            continue
        x_value = _number(raw_x)
        if x_value is None:
            continue
        line_value = (
            parameters.get(selected_line) if selected_line is not None else None
        )
        key = comparison_key(line_value)
        if key not in grouped:
            grouped[key] = (line_value, [])
        grouped[key][1].append(
            (
                x_value,
                CurvePointDTO(
                    x=float(x_value),
                    configuration_index=configuration.configuration_index,
                    simulations=configuration.simulations,
                    successes=configuration.successes,
                    success_rate=configuration.success_rate,
                ),
            )
        )

    lines = [
        CurveLineDTO(
            value=value,
            points=[point for _, point in sorted(points, key=lambda item: item[0])],
        )
        for value, points in sorted(
            grouped.values(), key=lambda entry: _line_sort_key(entry[0])
        )
    ]
    return SuccessCurveDTO(
        x_parameters=x_parameters,
        line_parameters=varying,
        x=selected_x,
        line=selected_line,
        fixed=fixed,
        lines=lines,
    )
