"""Run operations over the fbf-api service."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Literal, cast
from uuid import UUID

from fastapi import status
from pydantic import BaseModel

from fbf.ui.errors import RequestError
from fbf.ui.orchestration.api_client import (
    ApiClient,
    OutcomeAnswer,
    RunAnswer,
    RunPageAnswer,
)
from fbf.ui.orchestration.study_service import CORE_ERRORS, StudyConfigDTO, StudyService
from fbf.ui.percentiles import linear_percentile

RunState = Literal["queued", "running", "paused", "completed", "failed", "cancelled"]


class RunDTO(BaseModel):
    """A run as the UI exposes it."""

    uuid: str
    study_name: str
    state: RunState
    units: int
    batches_total: int
    batches_completed: int
    progress_percentage: float
    definition_hash: str
    data_hash: str
    core_version: str
    created_at: str
    started_at: str | None
    finished_at: str | None
    error: str | None


class RunPageDTO(BaseModel):
    """One page of runs."""

    runs: list[RunDTO]
    next: str | None


class ResultsConfigurationDTO(BaseModel):
    """Summary of one configuration in a run's results."""

    configuration_index: int
    parameters: dict[str, int | bool | str]
    simulations: int
    successes: int
    success_rate: float | None
    lowest_final_wealth: str | None
    median_final_wealth: str | None
    highest_final_wealth: str | None
    mean_final_wealth: str | None
    worst_drawdown: float | None
    mean_max_drawdown: float | None


class ResultsDTO(BaseModel):
    """The results summary of a run."""

    complete: bool
    currency: str | None
    configurations: list[ResultsConfigurationDTO]


class TerminalWealthStatsDTO(BaseModel):
    """Aggregated terminal wealth statistics across all simulation units."""

    min: float
    max: float
    mean: float
    median: float
    p10: float
    p25: float
    p75: float
    p90: float


class FailureMonthBucketDTO(BaseModel):
    """A single bucket in the failure-month histogram."""

    month: int
    count: int


class FailureMonthsHistogramDTO(BaseModel):
    """Histogram of when simulations failed."""

    histogram: list[FailureMonthBucketDTO]


class MaxDrawdownStatsDTO(BaseModel):
    """Aggregated max-drawdown statistics."""

    min: float | None
    max: float | None
    mean: float | None
    median: float | None


class CohortDTO(BaseModel):
    """A cohort of a configuration."""

    cohort_index: int
    cohort_date: str


class NotableCohortsDTO(BaseModel):
    """Cohort indexes at notable positions of terminal wealth."""

    lowest: int
    median: int
    highest: int


class ResultStatisticsDTO(BaseModel):
    """Aggregated per-unit statistics for one configuration."""

    run_id: str
    configuration_index: int
    total_units: int
    success_count: int
    failure_count: int
    terminal_wealth: TerminalWealthStatsDTO
    failure_months: FailureMonthsHistogramDTO
    max_drawdown: MaxDrawdownStatsDTO
    cohorts: list[CohortDTO]
    notable_cohorts: NotableCohortsDTO


class CohortGridDataDTO(BaseModel):
    """DTO containing the cohort × horizon grid data."""

    success: list[list[bool | None]]
    failure_month: list[list[int | None]]
    terminal_wealth: list[list[float | None]]


class CohortGridDTO(BaseModel):
    """DTO providing the cohort × horizon success/failure grid for a parameter set."""

    run_id: str
    cohorts: list[str]
    horizons: list[int]
    parameters: dict[str, int | bool | str]
    grid: CohortGridDataDTO
    total_units: int
    success_count: int
    failure_count: int


class TrajectoryMonthDTO(BaseModel):
    """One month of a cohort trajectory."""

    date: str
    wealth: float


class TrajectoryDTO(BaseModel):
    """The trajectory of one cohort of a configuration."""

    configuration_index: int
    cohort_index: int
    cohort_date: str
    success: bool
    failure_month: int | None
    final_wealth: float
    months: list[TrajectoryMonthDTO]


def run_dto(answer: RunAnswer) -> RunDTO:
    total = answer["batches_total"]
    completed = answer["batches_completed"]
    progress = completed / total * 100.0 if total else 0.0
    return RunDTO(
        uuid=answer["uuid"],
        study_name=answer["study_name"],
        state=cast(RunState, answer["state"]),
        units=answer["units"],
        batches_total=total,
        batches_completed=completed,
        progress_percentage=progress,
        definition_hash=answer["definition_hash"],
        data_hash=answer["data_hash"],
        core_version=answer["core_version"],
        created_at=answer["created_at"],
        started_at=answer["started_at"],
        finished_at=answer["finished_at"],
        error=answer["error"],
    )


def create_run(client: ApiClient, config_dto: StudyConfigDTO) -> RunDTO:
    """Build a study definition from the form and submit it to the service."""
    try:
        text = StudyService().definition_text(config_dto)
    except CORE_ERRORS as err:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST, "INVALID_STUDY", str(err)
        ) from err
    answer: RunAnswer = client.create_run(text)
    return run_dto(answer)


def list_runs(
    client: ApiClient, state: str | None = None, before: str | None = None
) -> RunPageDTO:
    """Return one page of runs."""
    page: RunPageAnswer = client.runs(state=state, before=before)
    return RunPageDTO(
        runs=[run_dto(item) for item in page["runs"]],
        next=page["next"],
    )


def get_run(client: ApiClient, uuid: UUID | str) -> RunDTO:
    """Return one run."""
    return run_dto(client.run(uuid))


def cancel_run(client: ApiClient, uuid: UUID | str) -> RunDTO:
    """Cancel one run."""
    return run_dto(client.cancel(uuid))


def delete_run(client: ApiClient, uuid: UUID | str) -> None:
    """Delete one run and its results."""
    client.delete(uuid)


def pause_run(client: ApiClient, uuid: UUID | str) -> RunDTO:
    """Pause one run."""
    return run_dto(client.pause(uuid))


def resume_run(client: ApiClient, uuid: UUID | str) -> RunDTO:
    """Resume one run."""
    return run_dto(client.resume(uuid))


def get_results(client: ApiClient, uuid: UUID | str) -> ResultsDTO:
    """Return the results summary of a run."""
    answer = client.results(uuid)
    configurations: list[ResultsConfigurationDTO] = []
    for item in answer["configurations"]:
        simulations = item["simulations"]
        successes = item["successes"]
        configurations.append(
            ResultsConfigurationDTO(
                configuration_index=item["configuration_index"],
                parameters=item["parameters"],
                simulations=simulations,
                successes=successes,
                success_rate=successes / simulations if simulations else None,
                lowest_final_wealth=item["lowest_final_wealth"],
                median_final_wealth=item["median_final_wealth"],
                highest_final_wealth=item["highest_final_wealth"],
                mean_final_wealth=item["mean_final_wealth"],
                worst_drawdown=item["worst_drawdown"],
                mean_max_drawdown=item["mean_max_drawdown"],
            )
        )
    currency = (
        answer["configurations"][0]["currency"]
        if answer["configurations"]
        else None
    )
    return ResultsDTO(
        complete=answer["complete"],
        currency=currency,
        configurations=configurations,
    )


def find_configuration(results: ResultsDTO, index: int) -> ResultsConfigurationDTO:
    """Find one configuration in a results summary."""
    for configuration in results.configurations:
        if configuration.configuration_index == index:
            return configuration
    raise RequestError(
        status.HTTP_404_NOT_FOUND,
        "CONFIGURATION_NOT_FOUND",
        f"Configuration {index} not found.",
    )


def initial_wealth(definition: dict[str, object]) -> Decimal:
    """Read the initial wealth amount from a run definition."""
    raw = definition.get("initial_wealth")
    if isinstance(raw, dict):
        raw = raw.get("amount")
    try:
        if raw is None:
            raise ValueError("missing initial wealth")
        return Decimal(str(raw))
    except (InvalidOperation, ValueError) as err:
        raise RequestError(
            status.HTTP_502_BAD_GATEWAY,
            "not_the_service",
            "The definition of the run does not have an initial wealth.",
        ) from err


def _statistics(
    run_id: str,
    configuration_index: int,
    outcomes: list[OutcomeAnswer],
) -> ResultStatisticsDTO:
    total = len(outcomes)
    success_count = sum(1 for outcome in outcomes if outcome["success"])
    failure_count = total - success_count

    wealth_values = sorted(Decimal(outcome["final_wealth"]) for outcome in outcomes)
    wealth = [float(value) for value in wealth_values]
    mean_wealth = float(sum(wealth_values, Decimal(0)) / total)

    month_counts: dict[int, int] = {}
    for outcome in outcomes:
        failure_month = outcome["failure_month"]
        if failure_month is not None:
            month_counts[failure_month] = month_counts.get(failure_month, 0) + 1
    histogram = [
        FailureMonthBucketDTO(month=month, count=month_counts[month])
        for month in sorted(month_counts)
    ]

    drawdowns = sorted(
        float(outcome["max_drawdown"])
        for outcome in outcomes
        if outcome["max_drawdown"] is not None
    )
    if drawdowns:
        max_drawdown = MaxDrawdownStatsDTO(
            min=drawdowns[0],
            max=drawdowns[-1],
            mean=sum(drawdowns) / len(drawdowns),
            median=linear_percentile(drawdowns, 0.5),
        )
    else:
        max_drawdown = MaxDrawdownStatsDTO(
            min=None, max=None, mean=None, median=None
        )

    cohorts = [
        CohortDTO(
            cohort_index=outcome["cohort_index"],
            cohort_date=outcome["cohort_date"],
        )
        for outcome in sorted(outcomes, key=lambda item: item["cohort_index"])
    ]
    ordered = sorted(
        outcomes,
        key=lambda item: (
            Decimal(item["final_wealth"]),
            float("inf")
            if item["failure_month"] is None
            else float(item["failure_month"]),
            item["cohort_index"],
        ),
    )
    middle = (len(ordered) - 1) // 2
    notable = NotableCohortsDTO(
        lowest=ordered[0]["cohort_index"],
        median=ordered[middle]["cohort_index"],
        highest=ordered[-1]["cohort_index"],
    )

    return ResultStatisticsDTO(
        run_id=run_id,
        configuration_index=configuration_index,
        total_units=total,
        success_count=success_count,
        failure_count=failure_count,
        terminal_wealth=TerminalWealthStatsDTO(
            min=wealth[0],
            max=wealth[-1],
            mean=mean_wealth,
            median=linear_percentile(wealth, 0.5),
            p10=linear_percentile(wealth, 0.10),
            p25=linear_percentile(wealth, 0.25),
            p75=linear_percentile(wealth, 0.75),
            p90=linear_percentile(wealth, 0.90),
        ),
        failure_months=FailureMonthsHistogramDTO(histogram=histogram),
        max_drawdown=max_drawdown,
        cohorts=cohorts,
        notable_cohorts=notable,
    )


def get_statistics(
    client: ApiClient, uuid: UUID | str, index: int
) -> ResultStatisticsDTO:
    """Return aggregated statistics for one configuration of a run."""
    outcomes = client.outcomes(uuid, index)
    if not outcomes:
        raise RequestError(
            status.HTTP_404_NOT_FOUND,
            "CONFIGURATION_NOT_FOUND",
            f"Configuration {index} has no saved simulations.",
        )
    return _statistics(str(uuid), index, outcomes)


def _as_int(value: int | bool | str) -> int:
    return int(Decimal(str(value)))


def get_cohort_grid(
    client: ApiClient, uuid: UUID | str, index: int
) -> CohortGridDTO:
    """Return the cohort × horizon grid for the parameters of one configuration."""
    results = get_results(client, uuid)
    target = find_configuration(results, index)
    parameters = target.parameters
    if "horizon_years" not in parameters:
        raise RequestError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PARAMETERS",
            "The configuration has no horizon_years parameter.",
        )
    base_parameters = {
        name: value for name, value in parameters.items() if name != "horizon_years"
    }
    selected = [
        configuration
        for configuration in results.configurations
        if {
            name: value
            for name, value in configuration.parameters.items()
            if name != "horizon_years"
        }
        == base_parameters
    ]
    selected.sort(
        key=lambda configuration: _as_int(
            configuration.parameters["horizon_years"]
        )
    )
    outcomes_by_horizon: list[tuple[int, dict[str, OutcomeAnswer]]] = []
    for configuration in selected:
        horizon = _as_int(configuration.parameters["horizon_years"])
        outcomes = client.outcomes(uuid, configuration.configuration_index)
        if configuration.configuration_index == index and not outcomes:
            raise RequestError(
                status.HTTP_404_NOT_FOUND,
                "CONFIGURATION_NOT_FOUND",
                f"Configuration {index} has no saved simulations.",
            )
        outcomes_by_horizon.append(
            (
                horizon,
                {outcome["cohort_date"]: outcome for outcome in outcomes},
            )
        )

    horizons = [horizon for horizon, _ in outcomes_by_horizon]
    cohorts = sorted(
        {
            cohort_date
            for _, mapping in outcomes_by_horizon
            for cohort_date in mapping
        }
    )
    success: list[list[bool | None]] = []
    failure_month: list[list[int | None]] = []
    terminal_wealth: list[list[float | None]] = []
    for cohort_date in cohorts:
        success_row: list[bool | None] = []
        failure_row: list[int | None] = []
        wealth_row: list[float | None] = []
        for _, mapping in outcomes_by_horizon:
            outcome = mapping.get(cohort_date)
            if outcome is None:
                success_row.append(None)
                failure_row.append(None)
                wealth_row.append(None)
            else:
                success_row.append(outcome["success"])
                failure_row.append(outcome["failure_month"])
                wealth_row.append(float(Decimal(outcome["final_wealth"])))
        success.append(success_row)
        failure_month.append(failure_row)
        terminal_wealth.append(wealth_row)

    all_outcomes = [
        outcome for _, mapping in outcomes_by_horizon for outcome in mapping.values()
    ]
    success_count = sum(1 for outcome in all_outcomes if outcome["success"])
    return CohortGridDTO(
        run_id=str(uuid),
        cohorts=cohorts,
        horizons=horizons,
        parameters=base_parameters,
        grid=CohortGridDataDTO(
            success=success,
            failure_month=failure_month,
            terminal_wealth=terminal_wealth,
        ),
        total_units=len(all_outcomes),
        success_count=success_count,
        failure_count=len(all_outcomes) - success_count,
    )


def get_trajectory(
    client: ApiClient,
    uuid: UUID | str,
    index: int,
    cohort_index: int,
) -> TrajectoryDTO:
    """Return the trajectory of one cohort of a configuration."""
    cohort = client.trajectory(uuid, index, cohort_index)
    outcome = cohort["outcome"]
    return TrajectoryDTO(
        configuration_index=index,
        cohort_index=cohort["cohort_index"],
        cohort_date=cohort["cohort_date"],
        success=outcome["success"],
        failure_month=outcome["failure_month"],
        final_wealth=float(Decimal(outcome["final_wealth"])),
        months=[
            TrajectoryMonthDTO(
                date=month["date"], wealth=float(Decimal(month["wealth"]))
            )
            for month in cohort["months"]
        ],
    )
