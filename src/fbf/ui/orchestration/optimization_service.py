"""Background SWR optimization service.

Computes success rates across a withdrawal-rate grid for both the depletion
and capital-preservation criteria, then solves for the maximum safe withdrawal
rate per criterion through Core's solver.  All financial verdicts and SWR
solving come from ``fbf.core``.
"""

from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from typing import Any, Literal, Self

from fbf.core import (
    BuiltStudy,
    ExecutionOptions,
    build_study_plan,
    execute_study_plan,
    optimize_study_swr,
)
from fbf.core.domain.model.money import Currency, Money
from fbf.core.optimization import EvaluationOutcome
from fbf.core.study.builder import StudyConfiguration
from pydantic import BaseModel, Field, field_validator, model_validator

from fbf.ui.orchestration.execution_service import ExecutionStatus

logger = logging.getLogger(__name__)

_MAX_GRID_POINTS = 31
_MAX_DECIMAL_STRING_LENGTH = 32
_MAX_DECIMAL_DIGITS = 24
_MIN_DECIMAL_EXPONENT = -12
_MAX_DECIMAL_EXPONENT = 12
_FAILURE_MESSAGE = "The optimization failed. See the server log."
_DEPLETION_CRITERION_PROVENANCE_KEY = "criterion"


class SwrCriterion(StrEnum):
    """Success criterion used to evaluate a withdrawal rate."""

    DEPLETION = "depletion"
    PRESERVATION = "preservation"


def _grid_point_count(
    rate_min: Decimal, rate_max: Decimal, rate_step: Decimal
) -> int:
    """Return the number of grid points without materializing the grid."""
    span = Fraction(rate_max) - Fraction(rate_min)
    if span <= 0:
        return 0
    quotient = span / Fraction(rate_step)
    whole = quotient.numerator // quotient.denominator
    if quotient == whole:
        return whole + 1
    return whole + 2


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

    equity_allocation: Decimal = Field(
        ge=Decimal("0"), le=Decimal("1"), decimal_places=6, max_digits=7
    )
    horizon_years: int = Field(ge=1, le=60)
    data_dir: str | None = None
    initial_wealth: Decimal = Field(
        default=Decimal("1000000"),
        gt=Decimal("0"),
        le=Decimal("1000000000000"),
        decimal_places=2,
        max_digits=15,
    )
    target_success_rate: Decimal = Field(
        default=Decimal("0.95"),
        gt=Decimal("0"),
        le=Decimal("1"),
        decimal_places=6,
        max_digits=7,
    )
    rate_min: Decimal = Field(
        default=Decimal("0.03"),
        ge=Decimal("0.0001"),
        decimal_places=6,
        max_digits=7,
    )
    rate_max: Decimal = Field(
        default=Decimal("0.06"),
        gt=Decimal("0"),
        le=Decimal("0.10"),
        decimal_places=6,
        max_digits=7,
    )
    rate_step: Decimal = Field(
        default=Decimal("0.0025"),
        ge=Decimal("0.0001"),
        decimal_places=6,
        max_digits=24,
    )
    precision: Decimal = Field(
        default=Decimal("0.001"),
        ge=Decimal("0.0001"),
        le=Decimal("0.01"),
        decimal_places=6,
        max_digits=7,
    )

    @field_validator(
        "equity_allocation",
        "initial_wealth",
        "target_success_rate",
        "rate_min",
        "rate_max",
        "rate_step",
        "precision",
        mode="before",
    )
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

    @field_validator(
        "equity_allocation",
        "initial_wealth",
        "target_success_rate",
        "rate_min",
        "rate_max",
        "rate_step",
        "precision",
    )
    @classmethod
    def _require_finite_decimal(cls, value: Decimal) -> Decimal:
        _check_decimal_bounds(value, reject_non_finite=True)
        return value

    @model_validator(mode="after")
    def _validate_relations(self) -> Self:
        if self.rate_max <= self.rate_min:
            raise ValueError("rate_max must be greater than rate_min")
        if (
            _grid_point_count(self.rate_min, self.rate_max, self.rate_step)
            > _MAX_GRID_POINTS
        ):
            raise ValueError(f"rate grid must not exceed {_MAX_GRID_POINTS} points")
        return self

    def rate_grid(self) -> tuple[Decimal, ...]:
        """Return the withdrawal-rate grid with ``rate_max`` as the last point."""
        if _grid_point_count(self.rate_min, self.rate_max, self.rate_step) > _MAX_GRID_POINTS:
            raise ValueError(f"rate grid must not exceed {_MAX_GRID_POINTS} points")

        points: list[Decimal] = []
        current = self.rate_min
        while current < self.rate_max:
            if len(points) >= _MAX_GRID_POINTS:
                raise ValueError(f"rate grid must not exceed {_MAX_GRID_POINTS} points")
            points.append(current)
            current = current + self.rate_step
        points.append(self.rate_max)
        if len(points) > _MAX_GRID_POINTS:
            raise ValueError(f"rate grid must not exceed {_MAX_GRID_POINTS} points")
        return tuple(points)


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

    job_id: str
    equity_allocation: float
    horizon_years: int
    initial_wealth: float
    target_success_rate: float
    precision: float
    points: list[SwrCurvePointDTO]
    solutions: list[SwrSolutionDTO]


class OptimizationStateDTO(BaseModel):
    """Live state of an optimization job."""

    job_id: str
    status: ExecutionStatus
    phase: Literal["queued", "sweep", "solve", "done"]
    evaluations_completed: int = 0
    sweep_completed: int = 0
    sweep_total: int = 0
    error_message: str | None = None


@dataclass(frozen=True)
class _SimulationOutcome:
    """Result of running one simulation for a criterion and withdrawal rate."""

    success_count: int
    total_cohorts: int
    terminal_wealth: tuple[Decimal, ...]


def _build_config(
    request: SwrCurveRequest, criterion: SwrCriterion, withdrawal_rate: Decimal
) -> StudyConfiguration:
    data: dict[str, Any] = {
        "metadata": {"name": "SWR Optimization", "version": "1.0"},
        "allocation_policy": {
            "type": "ConstantAllocationPolicy",
            "equity_allocation": [str(request.equity_allocation)],
        },
        "withdrawal_policy": {
            "type": "FixedRealWithdrawalPolicy",
            "withdrawal_rate": [str(withdrawal_rate)],
        },
        "cohorts": {"horizon_years": [request.horizon_years]},
    }
    if criterion is SwrCriterion.PRESERVATION:
        data["final_value_target"] = ["1"]
    return StudyConfiguration.from_yaml(data)


def _build_study_plan(
    request: SwrCurveRequest,
    data_dir: str,
    criterion: SwrCriterion,
    withdrawal_rate: Decimal,
) -> BuiltStudy:
    config = _build_config(request, criterion, withdrawal_rate)
    initial_wealth = Money(request.initial_wealth, Currency.EUR)
    return build_study_plan(
        config, data_dir=data_dir, initial_wealth=initial_wealth
    )


def _run_simulation(
    request: SwrCurveRequest,
    data_dir: str,
    criterion: SwrCriterion,
    withdrawal_rate: Decimal,
) -> _SimulationOutcome:
    """Run one Core simulation for one criterion and withdrawal rate."""
    built = _build_study_plan(request, data_dir, criterion, withdrawal_rate)
    result = execute_study_plan(built, options=ExecutionOptions(summary_only=True))
    results = result.results
    if not results:
        raise ValueError("Study produced zero cohorts")

    success_count = 0
    terminal_wealth: list[Decimal] = []
    for simulation in results:
        statistics = simulation.statistics
        if statistics.success:
            success_count += 1
        terminal_wealth.append(statistics.final_wealth.amount)
    return _SimulationOutcome(
        success_count=success_count,
        total_cohorts=len(results),
        terminal_wealth=tuple(terminal_wealth),
    )


@dataclass
class _JobRecord:
    state: OptimizationStateDTO
    cancel_event: threading.Event
    done_event: threading.Event
    request: SwrCurveRequest
    data_dir: str
    grid: tuple[Decimal, ...]
    cache: dict[tuple[SwrCriterion, Decimal], _SimulationOutcome] = field(
        default_factory=dict
    )
    terminal_wealth: dict[Decimal, tuple[float, ...]] = field(default_factory=dict)
    result: SwrCurveResultDTO | None = None
    future: Future[Any] | None = None


_TERMINAL_STATES: frozenset[ExecutionStatus] = frozenset(
    {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    }
)


class _JobCancelledError(Exception):
    """Internal signal that a job was cancelled."""


class OptimizationService:
    """Thread-safe background runner for SWR curve computation."""

    def __init__(self, max_workers: int = 1, max_finished_jobs: int = 20) -> None:
        if max_finished_jobs < 0:
            raise ValueError("max_finished_jobs must be non-negative")
        self._lock = threading.Lock()
        self._jobs: dict[str, _JobRecord] = {}
        self._finished_order: list[str] = []
        self._max_finished_jobs = max_finished_jobs
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="fbf-swr"
        )

    def submit(self, request: SwrCurveRequest, data_dir: str) -> OptimizationStateDTO:
        """Validate the configuration and queue an optimization job."""
        grid = request.rate_grid()
        probe = _build_study_plan(
            request, data_dir, SwrCriterion.DEPLETION, grid[0]
        )
        if not probe.plan.units:
            raise ValueError("Study produced zero cohorts")

        job_id = uuid.uuid4().hex[:12]
        state = OptimizationStateDTO(
            job_id=job_id,
            status=ExecutionStatus.QUEUED,
            phase="queued",
            sweep_total=2 * len(grid),
        )
        record = _JobRecord(
            state=state,
            cancel_event=threading.Event(),
            done_event=threading.Event(),
            request=request,
            data_dir=data_dir,
            grid=grid,
        )
        with self._lock:
            self._jobs[job_id] = record
            record.future = self._executor.submit(self._run_job, job_id)
        return state

    def get_state(self, job_id: str) -> OptimizationStateDTO | None:
        """Return the current state for a job, or ``None`` if unknown."""
        with self._lock:
            record = self._jobs.get(job_id)
            return None if record is None else record.state

    def get_result(self, job_id: str) -> SwrCurveResultDTO | None:
        """Return the result only when the job has completed."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status != ExecutionStatus.COMPLETED:
                return None
            return record.result

    def get_terminal_wealth(
        self, job_id: str, withdrawal_rate: Decimal
    ) -> tuple[float, ...] | None:
        """Return depletion-run terminal wealth for a grid rate, if completed."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status != ExecutionStatus.COMPLETED:
                return None
            return record.terminal_wealth.get(withdrawal_rate)

    def get_result_snapshot(
        self, job_id: str
    ) -> tuple[
        OptimizationStateDTO | None,
        SwrCurveResultDTO | None,
        dict[Decimal, tuple[float, ...]],
    ]:
        """Return state, result, and terminal wealth from one locked lookup."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None, None, {}
            return record.state, record.result, dict(record.terminal_wealth)

    def request_cancel_if_active(
        self, job_id: str
    ) -> tuple[OptimizationStateDTO | None, bool]:
        """Atomically request cancellation and report whether it was accepted."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None, False
            if record.state.status in _TERMINAL_STATES:
                return record.state, False
            record.cancel_event.set()
            if record.state.status == ExecutionStatus.QUEUED:
                record.state = record.state.model_copy(
                    update={"status": ExecutionStatus.CANCELLED}
                )
                record.result = None
                record.cache.clear()
                record.terminal_wealth.clear()
                self._mark_finished_locked(job_id)
            elif record.state.status == ExecutionStatus.RUNNING:
                record.state = record.state.model_copy(
                    update={"status": ExecutionStatus.CANCELLING}
                )
            return record.state, True

    def request_cancel(self, job_id: str) -> OptimizationStateDTO | None:
        """Request cancellation of a job."""
        return self.request_cancel_if_active(job_id)[0]

    def _wait_for_terminal(
        self, job_id: str, timeout: float | None = None
    ) -> OptimizationStateDTO | None:
        """Wait for a job to reach a terminal state (used by tests)."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None
            if record.state.status in _TERMINAL_STATES:
                return record.state
            done_event = record.done_event
        done_event.wait(timeout)
        return self.get_state(job_id)

    def shutdown(self, wait: bool = False) -> None:
        """Cancel pending and running jobs, then shut down the executor."""
        with self._lock:
            for job_id, record in list(self._jobs.items()):
                if record.state.status in _TERMINAL_STATES:
                    continue
                record.cancel_event.set()
                if record.future is not None:
                    record.future.cancel()
                if record.state.status == ExecutionStatus.QUEUED:
                    record.state = record.state.model_copy(
                        update={"status": ExecutionStatus.CANCELLED}
                    )
                    record.result = None
                    record.cache.clear()
                    record.terminal_wealth.clear()
                    self._mark_finished_locked(job_id)
                elif record.state.status == ExecutionStatus.RUNNING:
                    record.state = record.state.model_copy(
                        update={"status": ExecutionStatus.CANCELLING}
                    )
        self._executor.shutdown(wait=wait, cancel_futures=True)

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run_job(self, job_id: str) -> None:
        try:
            record = self._mark_running(job_id)
            if record is None:
                return
            self._execute(job_id, record)
        except _JobCancelledError:
            self._finish_cancelled(job_id)
        except Exception:
            logger.exception("Optimization job %s failed", job_id)
            self._finish_failed(job_id)

    def _mark_running(self, job_id: str) -> _JobRecord | None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status in _TERMINAL_STATES:
                return None
            if record.cancel_event.is_set():
                record.state = record.state.model_copy(
                    update={"status": ExecutionStatus.CANCELLING}
                )
                return record
            record.state = record.state.model_copy(
                update={
                    "status": ExecutionStatus.RUNNING,
                    "phase": "sweep",
                }
            )
            return record

    def _execute(self, job_id: str, record: _JobRecord) -> None:
        request = record.request
        criteria = (SwrCriterion.DEPLETION, SwrCriterion.PRESERVATION)

        for criterion in criteria:
            for rate in record.grid:
                self._evaluate_outcome(job_id, record, criterion, rate)
                self._mark_sweep_progress(job_id)

        self._set_phase(job_id, "solve")
        solutions: list[SwrSolutionDTO] = []
        for criterion in criteria:
            self._raise_if_cancelled(record)
            evaluator = _CriterionEvaluator(self, job_id, record, criterion)
            domain_min, domain_max = _solver_domain(record, criterion)
            solver_outcome = optimize_study_swr(
                evaluator,
                domain_min=domain_min,
                domain_max=domain_max,
                precision=request.precision,
            )
            self._raise_if_cancelled(record)
            solutions.append(
                self._build_solution(
                    job_id, record, criterion, solver_outcome.candidate_value
                )
            )

        points = self._build_points(record)
        result = SwrCurveResultDTO(
            job_id=job_id,
            equity_allocation=float(request.equity_allocation),
            horizon_years=request.horizon_years,
            initial_wealth=float(request.initial_wealth),
            target_success_rate=float(request.target_success_rate),
            precision=float(request.precision),
            points=points,
            solutions=solutions,
        )
        self._complete_job(job_id, result)

    def _evaluate_outcome(
        self,
        job_id: str,
        record: _JobRecord,
        criterion: SwrCriterion,
        withdrawal_rate: Decimal,
    ) -> _SimulationOutcome:
        self._raise_if_cancelled(record)
        key = (criterion, withdrawal_rate)
        cached = record.cache.get(key)
        if cached is not None:
            return cached

        outcome = _run_simulation(
            record.request, record.data_dir, criterion, withdrawal_rate
        )
        if outcome.total_cohorts <= 0:
            raise ValueError("Study produced zero cohorts")
        self._increment_evaluations(job_id)
        self._raise_if_cancelled(record)

        record.cache[key] = outcome
        if (
            criterion is SwrCriterion.DEPLETION
            and withdrawal_rate in record.grid
        ):
            record.terminal_wealth[withdrawal_rate] = tuple(
                float(value) for value in outcome.terminal_wealth
            )
        return outcome

    def _build_solution(
        self,
        job_id: str,
        record: _JobRecord,
        criterion: SwrCriterion,
        candidate: Decimal | None,
    ) -> SwrSolutionDTO:
        if candidate is None:
            return SwrSolutionDTO(
                criterion=criterion,
                status="none",
                withdrawal_rate=None,
                success_rate=None,
            )
        outcome = self._evaluate_outcome(job_id, record, criterion, candidate)
        status: Literal["found", "at_range_maximum"] = (
            "at_range_maximum"
            if candidate == record.request.rate_max
            else "found"
        )
        return SwrSolutionDTO(
            criterion=criterion,
            status=status,
            withdrawal_rate=float(candidate),
            success_rate=_rate(outcome),
        )

    @staticmethod
    def _build_points(record: _JobRecord) -> list[SwrCurvePointDTO]:
        points: list[SwrCurvePointDTO] = []
        for rate in record.grid:
            depletion = record.cache[(SwrCriterion.DEPLETION, rate)]
            preservation = record.cache[(SwrCriterion.PRESERVATION, rate)]
            points.append(
                SwrCurvePointDTO(
                    withdrawal_rate=float(rate),
                    total_cohorts=depletion.total_cohorts,
                    depletion_success_count=depletion.success_count,
                    preservation_success_count=preservation.success_count,
                    depletion_success_rate=_rate(depletion),
                    preservation_success_rate=_rate(preservation),
                )
            )
        return points

    @staticmethod
    def _raise_if_cancelled(record: _JobRecord) -> None:
        if record.cancel_event.is_set():
            raise _JobCancelledError()

    def _increment_evaluations(self, job_id: str) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status in _TERMINAL_STATES:
                return
            record.state = record.state.model_copy(
                update={
                    "evaluations_completed": record.state.evaluations_completed
                    + 1
                }
            )

    def _mark_sweep_progress(self, job_id: str) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status != ExecutionStatus.RUNNING:
                return
            record.state = record.state.model_copy(
                update={"sweep_completed": record.state.sweep_completed + 1}
            )

    def _set_phase(self, job_id: str, phase: Literal["solve"]) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status != ExecutionStatus.RUNNING:
                return
            record.state = record.state.model_copy(update={"phase": phase})

    def _complete_job(self, job_id: str, result: SwrCurveResultDTO) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status in _TERMINAL_STATES:
                return
            if (
                record.cancel_event.is_set()
                or record.state.status == ExecutionStatus.CANCELLING
            ):
                record.state = record.state.model_copy(
                    update={"status": ExecutionStatus.CANCELLED}
                )
                record.result = None
                record.cache.clear()
                record.terminal_wealth.clear()
                self._mark_finished_locked(job_id)
                return
            record.result = result
            record.state = record.state.model_copy(
                update={"status": ExecutionStatus.COMPLETED, "phase": "done"}
            )
            record.cache.clear()
            self._mark_finished_locked(job_id)

    def _finish_cancelled(self, job_id: str) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status in _TERMINAL_STATES:
                return
            record.state = record.state.model_copy(
                update={"status": ExecutionStatus.CANCELLED}
            )
            record.result = None
            record.cache.clear()
            record.terminal_wealth.clear()
            self._mark_finished_locked(job_id)

    def _finish_failed(self, job_id: str) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.state.status in _TERMINAL_STATES:
                return
            record.state = record.state.model_copy(
                update={
                    "status": ExecutionStatus.FAILED,
                    "error_message": _FAILURE_MESSAGE,
                }
            )
            record.result = None
            record.cache.clear()
            record.terminal_wealth.clear()
            self._mark_finished_locked(job_id)

    def _mark_finished_locked(self, job_id: str) -> None:
        record = self._jobs.get(job_id)
        if record is None:
            return
        record.done_event.set()
        if job_id not in self._finished_order:
            self._finished_order.append(job_id)
        self._evict_locked()

    def _evict_locked(self) -> None:
        while len(self._finished_order) > self._max_finished_jobs:
            oldest = self._finished_order.pop(0)
            record = self._jobs.pop(oldest, None)
            if record is not None:
                record.result = None
                record.cache.clear()
                record.terminal_wealth.clear()


def _reaches_target(outcome: _SimulationOutcome, target: Decimal) -> bool:
    """Return whether an outcome meets the target using exact fractions."""
    return Fraction(outcome.success_count, outcome.total_cohorts) >= Fraction(target)


def _solver_domain(
    record: _JobRecord, criterion: SwrCriterion
) -> tuple[Decimal, Decimal]:
    """Narrow the solver to the bracket around the highest qualifying grid rate."""
    grid = record.grid
    target = record.request.target_success_rate
    highest_qualifying: int | None = None
    for index, rate in enumerate(grid):
        outcome = record.cache[(criterion, rate)]
        if _reaches_target(outcome, target):
            highest_qualifying = index
    if highest_qualifying is None:
        return record.request.rate_min, record.request.rate_max
    if highest_qualifying == len(grid) - 1:
        return grid[-2], grid[-1]
    return grid[highest_qualifying], grid[highest_qualifying + 1]


class _CriterionEvaluator:
    """Bridge between the service cache and Core's SWR solver protocol."""

    def __init__(
        self,
        service: OptimizationService,
        job_id: str,
        record: _JobRecord,
        criterion: SwrCriterion,
    ) -> None:
        self._service = service
        self._job_id = job_id
        self._record = record
        self._criterion = criterion

    def evaluate(self, candidate: Decimal) -> EvaluationOutcome:
        outcome = self._service._evaluate_outcome(
            self._job_id, self._record, self._criterion, candidate
        )
        success = _reaches_target(
            outcome, self._record.request.target_success_rate
        )
        return EvaluationOutcome(
            success=success,
            provenance={_DEPLETION_CRITERION_PROVENANCE_KEY: self._criterion.value},
        )


def _rate(outcome: _SimulationOutcome) -> float:
    return outcome.success_count / outcome.total_cohorts
