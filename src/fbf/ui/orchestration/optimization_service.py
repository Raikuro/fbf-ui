"""SWR optimization as a study over the fbf-api service."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from enum import StrEnum
from itertools import pairwise
from typing import Any, Literal
from uuid import UUID

from fastapi import status
from fbf.core import StudyConfiguration, StudyDefinition
from fbf.core.domain.model.money import Currency, Money
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fbf.ui.errors import RequestError
from fbf.ui.orchestration import run_service
from fbf.ui.orchestration.api_client import (
    ApiClient,
    HighestRateAnswer,
    HighestRatesAnswer,
)
from fbf.ui.orchestration.run_service import (
    ResultsConfigurationDTO,
    RunDTO,
)
from fbf.ui.orchestration.study_service import CORE_ERRORS

_MAX_DECIMAL_STRING_LENGTH = 32
_MAX_DECIMAL_DIGITS = 24
_MIN_DECIMAL_EXPONENT = -12
_MAX_DECIMAL_EXPONENT = 12


class SwrCriterion(StrEnum):
    """Success criterion used to evaluate a withdrawal rate."""

    DEPLETION = "depletion"
    PRESERVATION = "preservation"


def _check_decimal_bounds(value: Decimal, *, reject_non_finite: bool) -> None:
    """Reject decimals whose exponent or digit count could blow up arithmetic."""
    if not value.is_finite():
        if reject_non_finite:
            raise ValueError("must be a finite decimal")
        return
    decimal_tuple = value.as_tuple()
    exponent = decimal_tuple.exponent
    if (
        isinstance(exponent, int)
        and not _MIN_DECIMAL_EXPONENT <= exponent <= _MAX_DECIMAL_EXPONENT
    ):
        raise ValueError("decimal exponent is out of range")
    if len(decimal_tuple.digits) > _MAX_DECIMAL_DIGITS:
        raise ValueError("decimal has too many digits")


class SwrCurveRequest(BaseModel):
    """Validated request for an SWR curve computation."""

    model_config = ConfigDict(extra="forbid")

    equity_allocation: Decimal = Field(
        ge=Decimal("0"), le=Decimal("1"), decimal_places=6, max_digits=7
    )
    horizon_years: int = Field(ge=1, le=60)
    initial_wealth: Decimal = Field(
        default=Decimal("1000000"),
        gt=Decimal("0"),
        le=Decimal("1000000000000"),
        decimal_places=2,
        max_digits=15,
    )

    @field_validator("equity_allocation", "initial_wealth", mode="before")
    @classmethod
    def _guard_unbounded_decimal(cls, value: Any) -> Any:
        if isinstance(value, Decimal):
            _check_decimal_bounds(value, reject_non_finite=False)
            return value
        if isinstance(value, str):
            stripped = value.strip()
            if len(stripped) > _MAX_DECIMAL_STRING_LENGTH:
                raise ValueError("decimal value is too long")
            try:
                parsed = Decimal(stripped)
            except InvalidOperation:
                return value
            _check_decimal_bounds(parsed, reject_non_finite=False)
            return value
        return value

    @field_validator("equity_allocation", "initial_wealth")
    @classmethod
    def _require_finite_decimal(cls, value: Decimal) -> Decimal:
        _check_decimal_bounds(value, reject_non_finite=True)
        return value


class SwrCurvePointDTO(BaseModel):
    """Success rates at a single withdrawal-rate grid point."""

    withdrawal_rate: float
    total_cohorts: int
    depletion_success_count: int
    preservation_success_count: int
    depletion_success_rate: float
    preservation_success_rate: float


class SwrSolutionDTO(BaseModel):
    """Maximum safe withdrawal rate for one criterion."""

    criterion: SwrCriterion
    status: Literal["found", "at_range_maximum", "none"]
    withdrawal_rate: float | None
    success_rate: float | None


class SwrCurveResultDTO(BaseModel):
    """Completed SWR curve and solutions for one request."""

    run_id: str
    equity_allocation: float
    horizon_years: int
    initial_wealth: float
    target_success_rate: float
    precision: float
    points: list[SwrCurvePointDTO]
    solutions: list[SwrSolutionDTO]


def _search_configuration(request: SwrCurveRequest) -> StudyConfiguration:
    rates = [
        str(Decimal(index) / Decimal("1000")) for index in range(101)
    ]
    data: dict[str, Any] = {
        "metadata": {"name": "SWR Optimization", "version": "1.0"},
        "allocation_policy": {
            "type": "ConstantAllocationPolicy",
            "equity_allocation": [str(request.equity_allocation)],
        },
        "withdrawal_policy": {
            "type": "FixedRealWithdrawalPolicy",
            "withdrawal_rate": rates,
        },
        "cohorts": {"horizon_years": [request.horizon_years]},
        "final_value_target": ["0", "1"],
    }
    return StudyConfiguration.from_yaml(data)


def submit_search(client: ApiClient, request: SwrCurveRequest) -> RunDTO:
    """Submit the standard SWR search study to the service."""
    try:
        config = _search_configuration(request)
        text = StudyDefinition(
            config, Money(request.initial_wealth, Currency.EUR)
        ).to_text()
    except CORE_ERRORS as err:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST, "INVALID_STUDY", str(err)
        ) from err
    answer = client.create_run(text)
    return run_service.run_dto(answer)


def _not_search(message: str) -> RequestError:
    return RequestError(status.HTTP_409_CONFLICT, "NOT_A_RATE_SEARCH", message)


def _as_decimal(value: int | bool | str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as err:
        raise _not_search("A parameter of the run is not a decimal.") from err


def _search_rates(
    configurations: list[ResultsConfigurationDTO],
) -> tuple[
    dict[Decimal, ResultsConfigurationDTO],
    dict[Decimal, ResultsConfigurationDTO],
]:
    if not configurations:
        raise _not_search("The run has no configurations.")
    required = {
        "equity_allocation",
        "horizon_years",
        "withdrawal_rate",
        "final_value_target",
    }
    for configuration in configurations:
        if not required <= set(configuration.parameters):
            raise _not_search("The run is not a withdrawal-rate search.")

    allocations = {
        _as_decimal(configuration.parameters["equity_allocation"])
        for configuration in configurations
    }
    horizons = {
        _as_decimal(configuration.parameters["horizon_years"])
        for configuration in configurations
    }
    targets = {
        _as_decimal(configuration.parameters["final_value_target"])
        for configuration in configurations
    }
    if len(allocations) != 1 or len(horizons) != 1:
        raise _not_search("The run is not a withdrawal-rate search.")
    if targets != {Decimal("0"), Decimal("1")}:
        raise _not_search("The run does not have both targets.")

    all_names = set().union(
        *(set(configuration.parameters) for configuration in configurations)
    )
    for name in all_names - required:
        values = set()
        for configuration in configurations:
            if name not in configuration.parameters:
                values.add(("<missing>", ""))
            else:
                value = configuration.parameters[name]
                values.add((type(value).__name__, str(value)))
        if len(values) > 1:
            raise _not_search("The run has another parameter that varies.")

    by_rate: dict[Decimal, dict[Decimal, ResultsConfigurationDTO]] = {}
    for configuration in configurations:
        rate = _as_decimal(configuration.parameters["withdrawal_rate"])
        target = _as_decimal(configuration.parameters["final_value_target"])
        targets_at_rate = by_rate.setdefault(rate, {})
        if target in targets_at_rate:
            raise _not_search("The run has duplicate configurations.")
        targets_at_rate[target] = configuration
    for targets_at_rate in by_rate.values():
        if set(targets_at_rate) != {Decimal("0"), Decimal("1")}:
            raise _not_search("A rate of the run does not have both targets.")

    if len(by_rate) < 2:
        raise _not_search("The run has only one withdrawal rate.")

    depletion = {
        rate: targets_at_rate[Decimal("0")]
        for rate, targets_at_rate in by_rate.items()
    }
    preservation = {
        rate: targets_at_rate[Decimal("1")]
        for rate, targets_at_rate in by_rate.items()
    }
    return depletion, preservation


def _completed_run(client: ApiClient, uuid: UUID | str) -> RunDTO:
    run = run_service.get_run(client, uuid)
    if run.state != "completed":
        raise RequestError(
            status.HTTP_409_CONFLICT,
            "RESULT_NOT_READY",
            f"Run {uuid!s} is not completed.",
        )
    return run


def _point(
    rate: Decimal,
    depletion: ResultsConfigurationDTO,
    preservation: ResultsConfigurationDTO,
) -> SwrCurvePointDTO:
    total = depletion.simulations
    depletion_rate = (
        depletion.successes / depletion.simulations
        if depletion.simulations
        else 0.0
    )
    preservation_rate = (
        preservation.successes / preservation.simulations
        if preservation.simulations
        else 0.0
    )
    return SwrCurvePointDTO(
        withdrawal_rate=float(rate),
        total_cohorts=total,
        depletion_success_count=depletion.successes,
        preservation_success_count=preservation.successes,
        depletion_success_rate=depletion_rate,
        preservation_success_rate=preservation_rate,
    )


def _solution(
    criterion: SwrCriterion,
    entry: HighestRateAnswer | None,
) -> SwrSolutionDTO:
    if entry is None or entry["withdrawal_rate"] is None:
        return SwrSolutionDTO(
            criterion=criterion,
            status="none",
            withdrawal_rate=None,
            success_rate=None,
        )
    withdrawal_rate = float(Decimal(entry["withdrawal_rate"]))
    outcome_status: Literal["found", "at_range_maximum"] = (
        "at_range_maximum" if entry["next_rate"] is None else "found"
    )
    successes = entry["successes"]
    simulations = entry["simulations"]
    success_rate = (
        successes / simulations
        if successes is not None and simulations
        else None
    )
    return SwrSolutionDTO(
        criterion=criterion,
        status=outcome_status,
        withdrawal_rate=withdrawal_rate,
        success_rate=success_rate,
    )


def _highest_rates(
    client: ApiClient, uuid: UUID | str, target: Decimal
) -> dict[Decimal, HighestRateAnswer]:
    answer: HighestRatesAnswer = client.highest_rates(uuid, target)
    mapped: dict[Decimal, HighestRateAnswer] = {}
    for entry in answer["rates"]:
        raw_target = entry["parameters"].get("final_value_target")
        if raw_target is not None:
            mapped[_as_decimal(raw_target)] = entry
    return mapped


def _initial_wealth(definition: dict[str, Any]) -> float:
    raw: Any = definition.get("initial_wealth")
    if isinstance(raw, dict):
        raw = raw.get("amount")
    try:
        if raw is None:
            raise ValueError("missing initial wealth")
        return float(Decimal(str(raw)))
    except (InvalidOperation, ValueError) as err:
        raise RequestError(
            status.HTTP_502_BAD_GATEWAY,
            "not_the_service",
            "The definition of the run does not have an initial wealth.",
        ) from err


def get_result(
    client: ApiClient, uuid: UUID | str, target_success_rate: Decimal
) -> tuple[SwrCurveResultDTO, RunDTO]:
    """Build the SWR curve and solutions from a completed search run."""
    target = Decimal(str(target_success_rate))
    run = _completed_run(client, uuid)
    results = run_service.get_results(client, uuid)
    depletion, preservation = _search_rates(results.configurations)
    rates = sorted(depletion)
    points = [
        _point(rate, depletion[rate], preservation[rate]) for rate in rates
    ]
    solutions_by_target = _highest_rates(client, uuid, target)
    solutions = [
        _solution(SwrCriterion.DEPLETION, solutions_by_target.get(Decimal("0"))),
        _solution(
            SwrCriterion.PRESERVATION, solutions_by_target.get(Decimal("1"))
        ),
    ]

    sample = depletion[rates[0]].parameters
    equity_allocation = float(_as_decimal(sample["equity_allocation"]))
    horizon_years = int(_as_decimal(sample["horizon_years"]))
    initial_wealth = _initial_wealth(client.definition(uuid))

    result = SwrCurveResultDTO(
        run_id=str(uuid),
        equity_allocation=equity_allocation,
        horizon_years=horizon_years,
        initial_wealth=initial_wealth,
        target_success_rate=float(target),
        precision=float(max(high - low for low, high in pairwise(rates))),
        points=points,
        solutions=solutions,
    )
    return result, run


def get_distribution(
    client: ApiClient, uuid: UUID | str, withdrawal_rate: Decimal
) -> tuple[SwrCurvePointDTO, tuple[float, ...], RunDTO]:
    """Build one withdrawal-rate point and the depletion terminal wealth."""
    run = _completed_run(client, uuid)
    results = run_service.get_results(client, uuid)
    depletion, preservation = _search_rates(results.configurations)
    requested = Decimal(str(withdrawal_rate))
    if requested not in depletion:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "RATE_NOT_IN_GRID",
            "The requested withdrawal rate is not a point in the result grid.",
        )
    point = _point(requested, depletion[requested], preservation[requested])
    outcomes = client.outcomes(
        uuid, depletion[requested].configuration_index
    )
    wealth = tuple(float(Decimal(outcome["final_wealth"])) for outcome in outcomes)
    return point, wealth, run
