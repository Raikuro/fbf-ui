"""Unit tests for the SWR optimization background service."""

from __future__ import annotations

import logging
import threading
from collections.abc import Generator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from fbf.ui.orchestration import optimization_service as opt
from fbf.ui.orchestration.execution_service import ExecutionStatus
from fbf.ui.orchestration.optimization_service import (
    OptimizationService,
    SwrCriterion,
    SwrCurveRequest,
    _build_config,
    _run_simulation,
    _SimulationOutcome,
)


@pytest.fixture(autouse=True)
def _stub_build_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub Core plan construction so unit tests stay on the fake simulation."""
    built = SimpleNamespace(plan=SimpleNamespace(units=(object(),)))
    monkeypatch.setattr(opt, "build_study_plan", lambda *args, **kwargs: built)


@pytest.fixture
def service() -> Generator[OptimizationService]:
    svc = OptimizationService()
    yield svc
    svc.shutdown(wait=True)


def _request(**overrides: Any) -> SwrCurveRequest:
    values: dict[str, Any] = {
        "equity_allocation": Decimal("1"),
        "horizon_years": 30,
    }
    values.update(overrides)
    return SwrCurveRequest(**values)


def _outcome(success_count: int, total: int = 10) -> _SimulationOutcome:
    return _SimulationOutcome(
        success_count=success_count,
        total_cohorts=total,
        terminal_wealth=tuple(Decimal(index) for index in range(total)),
    )


def _submit_and_wait(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
    request: SwrCurveRequest,
    fake: Any,
) -> tuple[str, Any]:
    monkeypatch.setattr(opt, "_run_simulation", fake)
    state = service.submit(request, "data")
    final = service._wait_for_terminal(state.job_id, timeout=2.0)
    assert final is not None
    return state.job_id, final


# ------------------------------------------------------------------
# Request validation and grid
# ------------------------------------------------------------------


def test_default_grid_includes_rate_max() -> None:
    grid = _request().rate_grid()
    assert len(grid) == 13
    assert grid[0] == Decimal("0.03")
    assert grid[1] == Decimal("0.0325")
    assert grid[-1] == Decimal("0.06")
    assert all(left < right for left, right in zip(grid, grid[1:], strict=False))


def test_grid_appends_rate_max_when_step_does_not_divide_span() -> None:
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.061"),
        rate_step=Decimal("0.01"),
    )
    assert request.rate_grid() == (
        Decimal("0.03"),
        Decimal("0.04"),
        Decimal("0.05"),
        Decimal("0.06"),
        Decimal("0.061"),
    )


def test_grid_step_larger_than_span_has_two_points() -> None:
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.035"),
        rate_step=Decimal("0.01"),
    )
    assert request.rate_grid() == (Decimal("0.03"), Decimal("0.035"))


def test_grid_allows_exactly_31_points() -> None:
    request = _request(
        rate_min=Decimal("0.001"),
        rate_max=Decimal("0.091"),
        rate_step=Decimal("0.003"),
    )
    grid = request.rate_grid()
    assert len(grid) == 31
    assert grid[-1] == Decimal("0.091")


def test_grid_rejects_more_than_31_points() -> None:
    with pytest.raises(ValidationError):
        _request(
            rate_min=Decimal("0.001"),
            rate_max=Decimal("0.094"),
            rate_step=Decimal("0.003"),
        )


def test_grid_limit_is_checked_without_materializing_list() -> None:
    with pytest.raises(ValidationError):
        _request(
            rate_min=Decimal("0.001"),
            rate_max=Decimal("0.094"),
            rate_step=Decimal("0.000000001"),
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("equity_allocation", Decimal("-0.01")),
        ("equity_allocation", Decimal("1.01")),
        ("equity_allocation", Decimal("NaN")),
        ("equity_allocation", Decimal("Infinity")),
        ("horizon_years", 0),
        ("horizon_years", 61),
        ("initial_wealth", Decimal("0")),
        ("initial_wealth", Decimal("NaN")),
        ("target_success_rate", Decimal("0")),
        ("target_success_rate", Decimal("1.01")),
        ("target_success_rate", Decimal("NaN")),
        ("rate_min", Decimal("0")),
        ("rate_min", Decimal("NaN")),
        ("rate_max", Decimal("0.03")),
        ("rate_max", Decimal("0.11")),
        ("rate_max", Decimal("Infinity")),
        ("rate_step", Decimal("0")),
        ("rate_step", Decimal("NaN")),
        ("precision", Decimal("0.00001")),
        ("precision", Decimal("0.02")),
        ("precision", Decimal("NaN")),
    ],
)
def test_request_rejects_invalid_values(field: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        _request(**{field: value})


def test_request_defaults() -> None:
    request = _request()
    assert request.initial_wealth == Decimal("1000000")
    assert request.target_success_rate == Decimal("0.95")
    assert request.rate_min == Decimal("0.03")
    assert request.rate_max == Decimal("0.06")
    assert request.rate_step == Decimal("0.0025")
    assert request.precision == Decimal("0.001")
    assert request.data_dir is None


# ------------------------------------------------------------------
# Config construction and Core simulation bridge
# ------------------------------------------------------------------


def test_build_config_for_both_criteria() -> None:
    request = _request(equity_allocation=Decimal("0.6"), horizon_years=25)
    depletion = _build_config(request, SwrCriterion.DEPLETION, Decimal("0.04"))
    preservation = _build_config(
        request, SwrCriterion.PRESERVATION, Decimal("0.04")
    )

    assert depletion.allocation_policy_type == "ConstantAllocationPolicy"
    assert depletion.allocation_policy_values == (Decimal("0.6"),)
    assert depletion.withdrawal_policy_type == "FixedRealWithdrawalPolicy"
    assert depletion.withdrawal_policy_values == (Decimal("0.04"),)
    assert depletion.horizon_years == (25,)
    assert depletion.final_value_target_values is None
    assert preservation.final_value_target_values == (Decimal("1"),)


def test_run_simulation_counts_core_verdicts_and_wealth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    fake_results = (
        SimpleNamespace(
            statistics=SimpleNamespace(
                success=False,
                final_wealth=SimpleNamespace(amount=Decimal("999")),
            )
        ),
        SimpleNamespace(
            statistics=SimpleNamespace(
                success=True,
                final_wealth=SimpleNamespace(amount=Decimal("1")),
            )
        ),
    )

    def fake_execute(
        built: Any, options: Any = None
    ) -> SimpleNamespace:
        captured["built"] = built
        captured["options"] = options
        return SimpleNamespace(results=fake_results)

    monkeypatch.setattr(
        opt, "build_study_plan", lambda *args, **kwargs: SimpleNamespace()
    )
    monkeypatch.setattr(opt, "execute_study_plan", fake_execute)

    outcome = _run_simulation(
        _request(),
        "data",
        SwrCriterion.PRESERVATION,
        Decimal("0.04"),
    )

    assert outcome.success_count == 1
    assert outcome.total_cohorts == 2
    assert outcome.terminal_wealth == (Decimal("999"), Decimal("1"))
    assert captured["options"].summary_only is True


def test_run_simulation_rejects_zero_cohorts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        opt, "build_study_plan", lambda *args, **kwargs: SimpleNamespace()
    )
    monkeypatch.setattr(
        opt,
        "execute_study_plan",
        lambda *args, **kwargs: SimpleNamespace(results=()),
    )
    with pytest.raises(ValueError, match="zero cohorts"):
        _run_simulation(
            _request(), "data", SwrCriterion.DEPLETION, Decimal("0.04")
        )


# ------------------------------------------------------------------
# Submit validation
# ------------------------------------------------------------------


def test_submit_raises_immediately_for_unusable_config(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_build(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("bad dataset")

    monkeypatch.setattr(opt, "build_study_plan", failing_build)
    with pytest.raises(ValueError, match="bad dataset"):
        service.submit(_request(), "data")
    assert service._jobs == {}


def test_submit_raises_for_zero_cohorts_probe(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        opt,
        "build_study_plan",
        lambda *args, **kwargs: SimpleNamespace(
            plan=SimpleNamespace(units=())
        ),
    )
    with pytest.raises(ValueError, match="zero cohorts"):
        service.submit(_request(), "data")


# ------------------------------------------------------------------
# Solutions and cache reuse
# ------------------------------------------------------------------


def test_both_criteria_points_and_found_solutions(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[SwrCriterion, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        if criterion is SwrCriterion.DEPLETION:
            return _outcome(10 if rate <= Decimal("0.045") else 0)
        return _outcome(10 if rate <= Decimal("0.035") else 0)

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
        precision=Decimal("0.001"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)
    result = service.get_result(job_id)

    assert final.status == ExecutionStatus.COMPLETED
    assert final.phase == "done"
    assert final.sweep_completed == 8
    assert final.sweep_total == 8
    assert result is not None
    assert [point.withdrawal_rate for point in result.points] == [
        0.03,
        0.04,
        0.05,
        0.06,
    ]
    assert [point.depletion_success_count for point in result.points] == [
        10,
        10,
        0,
        0,
    ]
    assert [point.preservation_success_count for point in result.points] == [
        10,
        0,
        0,
        0,
    ]
    assert all(point.total_cohorts == 10 for point in result.points)
    assert result.points[1].depletion_success_rate == 1.0
    assert result.points[1].preservation_success_rate == 0.0
    assert result.points[0].preservation_success_rate == 1.0

    assert [solution.criterion for solution in result.solutions] == [
        SwrCriterion.DEPLETION,
        SwrCriterion.PRESERVATION,
    ]
    depletion_solution, preservation_solution = result.solutions
    assert depletion_solution.status == "found"
    assert depletion_solution.withdrawal_rate is not None
    assert 0.04 <= depletion_solution.withdrawal_rate < 0.06
    assert depletion_solution.success_rate == 1.0
    assert preservation_solution.status == "found"
    assert preservation_solution.withdrawal_rate is not None
    assert 0.03 <= preservation_solution.withdrawal_rate < 0.04
    assert preservation_solution.success_rate == 1.0

    assert len(calls) == len(set(calls))
    assert final.evaluations_completed == len(calls)
    assert final.evaluations_completed > 8


def test_solution_at_range_maximum(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, final = _submit_and_wait(
        service,
        monkeypatch,
        _request(
            rate_min=Decimal("0.03"),
            rate_max=Decimal("0.04"),
            rate_step=Decimal("0.01"),
            target_success_rate=Decimal("0.5"),
        ),
        lambda *args: _outcome(10),
    )
    result = service.get_result(job_id)

    assert final.status == ExecutionStatus.COMPLETED
    assert result is not None
    assert len(result.solutions) == 2
    for solution in result.solutions:
        assert solution.status == "at_range_maximum"
        assert solution.withdrawal_rate == 0.04
        assert solution.success_rate == 1.0


def test_solution_none(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, final = _submit_and_wait(
        service,
        monkeypatch,
        _request(
            rate_min=Decimal("0.03"),
            rate_max=Decimal("0.04"),
            rate_step=Decimal("0.01"),
            target_success_rate=Decimal("0.5"),
        ),
        lambda *args: _outcome(0),
    )
    result = service.get_result(job_id)

    assert final.status == ExecutionStatus.COMPLETED
    assert result is not None
    for solution in result.solutions:
        assert solution.status == "none"
        assert solution.withdrawal_rate is None
        assert solution.success_rate is None


@pytest.mark.parametrize(
    ("criterion", "case", "expected_domain"),
    [
        (
            SwrCriterion.DEPLETION,
            "middle",
            (Decimal("0.04"), Decimal("0.05")),
        ),
        (
            SwrCriterion.DEPLETION,
            "highest",
            (Decimal("0.05"), Decimal("0.06")),
        ),
        (
            SwrCriterion.DEPLETION,
            "none",
            (Decimal("0.03"), Decimal("0.06")),
        ),
        (
            SwrCriterion.PRESERVATION,
            "middle",
            (Decimal("0.04"), Decimal("0.05")),
        ),
        (
            SwrCriterion.PRESERVATION,
            "highest",
            (Decimal("0.05"), Decimal("0.06")),
        ),
        (
            SwrCriterion.PRESERVATION,
            "none",
            (Decimal("0.03"), Decimal("0.06")),
        ),
    ],
)
def test_solver_domain_brackets_highest_qualifying_grid_rate(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
    criterion: SwrCriterion,
    case: str,
    expected_domain: tuple[Decimal, Decimal],
) -> None:
    domains: list[tuple[Decimal, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        run_criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        if run_criterion is not criterion:
            return _outcome(0)
        if case == "highest":
            return _outcome(10)
        if case == "none":
            return _outcome(0)
        return _outcome(10 if rate <= Decimal("0.04") else 0)

    real_solver = opt.optimize_study_swr

    def observing_solver(evaluator: Any, **kwargs: Any) -> Any:
        domains.append((kwargs["domain_min"], kwargs["domain_max"]))
        return real_solver(evaluator, **kwargs)

    monkeypatch.setattr(opt, "optimize_study_swr", observing_solver)
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
        precision=Decimal("0.001"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)
    result = service.get_result(job_id)

    assert final.status == ExecutionStatus.COMPLETED
    assert result is not None
    criterion_index = 0 if criterion is SwrCriterion.DEPLETION else 1
    assert domains[criterion_index] == expected_domain
    solution = next(
        item for item in result.solutions if item.criterion is criterion
    )
    if case == "none":
        assert solution.status == "none"
        assert solution.withdrawal_rate is None
        return
    assert solution.withdrawal_rate is not None
    highest_qualifying = (
        Decimal("0.06") if case == "highest" else Decimal("0.04")
    )
    assert solution.withdrawal_rate >= float(highest_qualifying)
    if case == "highest":
        assert solution.status == "at_range_maximum"
        assert solution.withdrawal_rate == float(Decimal("0.06"))
    else:
        assert solution.status == "found"


@pytest.mark.parametrize(
    "criterion", [SwrCriterion.DEPLETION, SwrCriterion.PRESERVATION]
)
def test_exact_target_counts_as_reaching(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
    criterion: SwrCriterion,
) -> None:
    domains: list[tuple[Decimal, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        run_criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        if run_criterion is not criterion:
            return _outcome(0)
        if rate <= Decimal("0.04"):
            return _outcome(19, 20)
        return _outcome(18, 20)

    real_solver = opt.optimize_study_swr

    def observing_solver(evaluator: Any, **kwargs: Any) -> Any:
        domains.append((kwargs["domain_min"], kwargs["domain_max"]))
        return real_solver(evaluator, **kwargs)

    monkeypatch.setattr(opt, "optimize_study_swr", observing_solver)
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.95"),
        precision=Decimal("0.001"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)
    result = service.get_result(job_id)

    assert final.status == ExecutionStatus.COMPLETED
    assert result is not None
    criterion_index = 0 if criterion is SwrCriterion.DEPLETION else 1
    assert domains[criterion_index] == (Decimal("0.04"), Decimal("0.05"))
    solution = next(
        item for item in result.solutions if item.criterion is criterion
    )
    assert solution.status == "found"
    assert solution.withdrawal_rate is not None
    assert solution.withdrawal_rate >= 0.04
    assert solution.success_rate == 0.95


def test_solver_endpoints_are_served_from_cache(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[SwrCriterion, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        return _outcome(10 if rate <= Decimal("0.04") else 0)

    real_solver = opt.optimize_study_swr

    def observing_solver(evaluator: Any, **kwargs: Any) -> Any:
        before = len(calls)
        evaluator.evaluate(kwargs["domain_min"])
        evaluator.evaluate(kwargs["domain_max"])
        assert len(calls) == before
        return real_solver(evaluator, **kwargs)

    monkeypatch.setattr(opt, "optimize_study_swr", observing_solver)
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
        precision=Decimal("0.001"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)

    assert final.status == ExecutionStatus.COMPLETED
    assert service.get_result(job_id) is not None


def test_cache_reuses_sweep_endpoints(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[SwrCriterion, Decimal]] = []
    solver_grid_rates: list[Decimal] = []
    solver_simulation_counts: list[int] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        count = 10 if rate <= Decimal("0.045") else 0
        return _outcome(count)

    real_solver = opt.optimize_study_swr

    def observing_solver(evaluator: Any, **kwargs: Any) -> Any:
        grid_rate = Decimal("0.03")
        solver_grid_rates.append(grid_rate)
        before = len(calls)
        evaluator.evaluate(grid_rate)
        solver_simulation_counts.append(len(calls) - before)
        return real_solver(evaluator, **kwargs)

    monkeypatch.setattr(opt, "optimize_study_swr", observing_solver)

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)

    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED
    assert len(calls) == len(set(calls))
    assert final.evaluations_completed == len(calls)
    assert final.evaluations_completed > final.sweep_total
    assert (SwrCriterion.DEPLETION, Decimal("0.03")) in calls
    assert (SwrCriterion.DEPLETION, Decimal("0.06")) in calls
    assert solver_grid_rates == [Decimal("0.03"), Decimal("0.03")]
    assert solver_simulation_counts == [0, 0]


# ------------------------------------------------------------------
# Terminal wealth and result visibility
# ------------------------------------------------------------------


def test_terminal_wealth_lookup_from_depletion_grid_run(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        if criterion is SwrCriterion.DEPLETION:
            return _SimulationOutcome(
                2, 2, (Decimal("100"), Decimal("200"))
            )
        return _SimulationOutcome(1, 2, (Decimal("-1"), Decimal("-2")))

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)
    assert final.status == ExecutionStatus.COMPLETED

    assert service.get_terminal_wealth(job_id, Decimal("0.03")) == (
        100.0,
        200.0,
    )
    assert service.get_terminal_wealth(job_id, Decimal("0.04")) == (
        100.0,
        200.0,
    )
    assert service.get_terminal_wealth(job_id, Decimal("0.035")) is None
    assert service.get_terminal_wealth(job_id, Decimal("0.06")) is None
    assert service.get_terminal_wealth("unknown", Decimal("0.03")) is None


def test_result_and_wealth_hidden_until_completion(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        started.set()
        assert release.wait(timeout=2.0)
        return _SimulationOutcome(1, 1, (Decimal("42"),))

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    monkeypatch.setattr(opt, "_run_simulation", fake)
    state = service.submit(request, "data")
    assert started.wait(timeout=2.0)

    running = service.get_state(state.job_id)
    assert running is not None
    assert running.status == ExecutionStatus.RUNNING
    assert service.get_result(state.job_id) is None
    assert service.get_terminal_wealth(state.job_id, Decimal("0.03")) is None

    release.set()
    final = service._wait_for_terminal(state.job_id, timeout=2.0)
    assert final is not None
    assert final.status == ExecutionStatus.COMPLETED
    assert service.get_result(state.job_id) is not None
    assert service.get_terminal_wealth(state.job_id, Decimal("0.03")) == (
        42.0,
    )


# ------------------------------------------------------------------
# Cancellation
# ------------------------------------------------------------------


def test_cancel_queued_job(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append(request.horizon_years)
        if request.horizon_years == 10:
            started.set()
            assert release.wait(timeout=2.0)
        return _SimulationOutcome(1, 1, (Decimal("1"),))

    monkeypatch.setattr(opt, "_run_simulation", fake)
    first = service.submit(
        _request(horizon_years=10, rate_max=Decimal("0.04"), rate_step=Decimal("0.01")),
        "data",
    )
    assert started.wait(timeout=2.0)

    second = service.submit(_request(horizon_years=20), "data")
    queued = service.get_state(second.job_id)
    assert queued is not None
    assert queued.status == ExecutionStatus.QUEUED

    cancelled = service.request_cancel(second.job_id)
    assert cancelled is not None
    assert cancelled.status == ExecutionStatus.CANCELLED
    after = service.get_state(second.job_id)
    assert after is not None
    assert after.status == ExecutionStatus.CANCELLED

    release.set()
    first_final = service._wait_for_terminal(first.job_id, timeout=2.0)
    assert first_final is not None
    assert first_final.status == ExecutionStatus.COMPLETED
    assert all(horizon == 10 for horizon in calls)


def test_cancel_during_sweep(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked = threading.Event()
    release = threading.Event()
    calls: list[tuple[SwrCriterion, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        if len(calls) == 2:
            blocked.set()
            assert release.wait(timeout=2.0)
        return _SimulationOutcome(1, 1, (Decimal("1"),))

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    monkeypatch.setattr(opt, "_run_simulation", fake)
    state = service.submit(request, "data")
    assert blocked.wait(timeout=2.0)

    running = service.get_state(state.job_id)
    assert running is not None
    assert running.status == ExecutionStatus.RUNNING
    assert running.phase == "sweep"

    cancelling = service.request_cancel(state.job_id)
    assert cancelling is not None
    assert cancelling.status == ExecutionStatus.CANCELLING

    release.set()
    final = service._wait_for_terminal(state.job_id, timeout=2.0)
    assert final is not None
    assert final.status == ExecutionStatus.CANCELLED
    assert service.get_result(state.job_id) is None
    assert service.get_terminal_wealth(state.job_id, Decimal("0.03")) is None
    assert len(calls) == 2


def test_cancel_during_solve(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked = threading.Event()
    release = threading.Event()
    calls: list[tuple[SwrCriterion, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        if (
            criterion is SwrCriterion.DEPLETION
            and rate not in request.rate_grid()
        ):
            blocked.set()
            assert release.wait(timeout=2.0)
            return _SimulationOutcome(0, 10, (Decimal("1"),))
        if criterion is SwrCriterion.DEPLETION:
            count = 10 if rate <= Decimal("0.045") else 0
        else:
            count = 10 if rate <= Decimal("0.05") else 0
        return _SimulationOutcome(count, 10, (Decimal("1"),))

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.06"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    monkeypatch.setattr(opt, "_run_simulation", fake)
    state = service.submit(request, "data")
    assert blocked.wait(timeout=2.0)

    running = service.get_state(state.job_id)
    assert running is not None
    assert running.status == ExecutionStatus.RUNNING
    assert running.phase == "solve"

    cancelling = service.request_cancel(state.job_id)
    assert cancelling is not None
    assert cancelling.status == ExecutionStatus.CANCELLING

    release.set()
    final = service._wait_for_terminal(state.job_id, timeout=2.0)
    assert final is not None
    assert final.status == ExecutionStatus.CANCELLED
    assert service.get_result(state.job_id) is None
    assert service.get_terminal_wealth(state.job_id, Decimal("0.03")) is None
    assert len(calls) == 9


def test_cancel_on_last_evaluation_never_completes(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked = threading.Event()
    release = threading.Event()
    calls: list[tuple[SwrCriterion, Decimal]] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append((criterion, rate))
        if len(calls) == 4:
            blocked.set()
            assert release.wait(timeout=2.0)
        return _SimulationOutcome(10, 10, (Decimal("1"),))

    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
        target_success_rate=Decimal("0.5"),
    )
    monkeypatch.setattr(opt, "_run_simulation", fake)
    state = service.submit(request, "data")
    assert blocked.wait(timeout=2.0)

    service.request_cancel(state.job_id)
    release.set()
    final = service._wait_for_terminal(state.job_id, timeout=2.0)

    assert final is not None
    assert final.status == ExecutionStatus.CANCELLED
    assert final.status != ExecutionStatus.COMPLETED
    assert service.get_result(state.job_id) is None
    assert service.get_terminal_wealth(state.job_id, Decimal("0.03")) is None
    assert len(calls) == 4


def test_cancel_unknown_job_returns_none(
    service: OptimizationService,
) -> None:
    assert service.request_cancel("missing") is None
    assert service.get_state("missing") is None
    assert service.get_result("missing") is None


# ------------------------------------------------------------------
# Failure and zero cohorts
# ------------------------------------------------------------------


def test_failure_sets_generic_error_and_logs(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fake(*args: Any) -> _SimulationOutcome:
        raise RuntimeError("secret internal /private/path")

    caplog.set_level(logging.ERROR)
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
    )
    job_id, final = _submit_and_wait(service, monkeypatch, request, fake)

    assert final.status == ExecutionStatus.FAILED
    assert final.error_message == "The optimization failed. See the server log."
    assert "secret" not in (final.error_message or "")
    assert service.get_result(job_id) is None
    assert service.get_terminal_wealth(job_id, Decimal("0.03")) is None
    assert "secret internal" in caplog.text


def test_zero_cohort_outcome_fails_without_division_error(
    service: OptimizationService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request(
        rate_min=Decimal("0.03"),
        rate_max=Decimal("0.04"),
        rate_step=Decimal("0.01"),
    )
    job_id, final = _submit_and_wait(
        service,
        monkeypatch,
        request,
        lambda *args: _SimulationOutcome(0, 0, ()),
    )
    assert final.status == ExecutionStatus.FAILED
    assert final.error_message == "The optimization failed. See the server log."
    assert service.get_result(job_id) is None


# ------------------------------------------------------------------
# Eviction and concurrency
# ------------------------------------------------------------------


def test_eviction_keeps_most_recent_finished_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = OptimizationService(max_workers=1, max_finished_jobs=2)
    try:
        monkeypatch.setattr(
            opt,
            "_run_simulation",
            lambda *args: _SimulationOutcome(1, 1, (Decimal("1"),)),
        )
        request = _request(
            rate_min=Decimal("0.03"),
            rate_max=Decimal("0.04"),
            rate_step=Decimal("0.01"),
        )
        jobs = []
        for _ in range(3):
            state = service.submit(request, "data")
            final = service._wait_for_terminal(state.job_id, timeout=2.0)
            assert final is not None
            assert final.status == ExecutionStatus.COMPLETED
            jobs.append(state.job_id)

        assert service.get_state(jobs[0]) is None
        assert service.get_result(jobs[0]) is None
        assert service.get_terminal_wealth(jobs[0], Decimal("0.03")) is None
        assert service.get_state(jobs[1]) is not None
        assert service.get_result(jobs[1]) is not None
        assert service.get_state(jobs[2]) is not None
    finally:
        service.shutdown(wait=True)


def test_eviction_never_drops_active_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = OptimizationService(max_workers=2, max_finished_jobs=1)
    started = threading.Event()
    release = threading.Event()

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        if request.horizon_years == 1:
            started.set()
            assert release.wait(timeout=3.0)
        return _SimulationOutcome(1, 1, (Decimal("1"),))

    try:
        monkeypatch.setattr(opt, "_run_simulation", fake)
        request_options = {
            "rate_min": Decimal("0.03"),
            "rate_max": Decimal("0.04"),
            "rate_step": Decimal("0.01"),
        }
        first = service.submit(
            _request(horizon_years=1, **request_options), "data"
        )
        assert started.wait(timeout=2.0)

        second = service.submit(
            _request(horizon_years=2, **request_options), "data"
        )
        second_final = service._wait_for_terminal(
            second.job_id, timeout=2.0
        )
        assert second_final is not None
        assert second_final.status == ExecutionStatus.COMPLETED

        third = service.submit(
            _request(horizon_years=3, **request_options), "data"
        )
        third_final = service._wait_for_terminal(third.job_id, timeout=2.0)
        assert third_final is not None
        assert third_final.status == ExecutionStatus.COMPLETED

        active = service.get_state(first.job_id)
        assert active is not None
        assert active.status == ExecutionStatus.RUNNING
        assert service.get_state(second.job_id) is None
        assert service.get_state(third.job_id) is not None

        release.set()
        first_final = service._wait_for_terminal(first.job_id, timeout=2.0)
        assert first_final is not None
        assert first_final.status == ExecutionStatus.COMPLETED
        assert service.get_state(first.job_id) is not None
        assert service.get_state(third.job_id) is None
    finally:
        release.set()
        service.shutdown(wait=True)


def test_concurrent_jobs_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = OptimizationService(max_workers=2)
    try:
        monkeypatch.setattr(
            opt,
            "_run_simulation",
            lambda *args: _SimulationOutcome(1, 1, (Decimal("1"),)),
        )
        request = _request(
            rate_min=Decimal("0.03"),
            rate_max=Decimal("0.04"),
            rate_step=Decimal("0.01"),
        )
        states = [service.submit(request, "data") for _ in range(4)]
        for state in states:
            final = service._wait_for_terminal(state.job_id, timeout=2.0)
            assert final is not None
            assert final.status == ExecutionStatus.COMPLETED
    finally:
        service.shutdown(wait=True)


# ------------------------------------------------------------------
# P12: decimal bounds and shutdown cancellation
# ------------------------------------------------------------------


_DECIMAL_FIELDS = [
    "equity_allocation",
    "initial_wealth",
    "target_success_rate",
    "rate_min",
    "rate_max",
    "rate_step",
    "precision",
]


@pytest.mark.parametrize("field", _DECIMAL_FIELDS)
@pytest.mark.parametrize(
    "value",
    [
        Decimal("1e-999999999"),
        Decimal("1e999999999"),
        "0." + "3" * 10000,
        Decimal("0." + "3" * 10000),
    ],
)
def test_request_rejects_unbounded_decimals_quickly(
    field: str, value: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    def exploding_fraction(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Fraction must not be called for invalid decimals")

    monkeypatch.setattr(opt, "Fraction", exploding_fraction)
    kwargs: dict[str, Any] = {
        "equity_allocation": Decimal("1"),
        "horizon_years": 30,
        field: value,
    }
    started = time.perf_counter()
    with pytest.raises(ValidationError):
        SwrCurveRequest(**kwargs)
    assert time.perf_counter() - started < 0.5


def test_request_decimal_place_and_magnitude_limits() -> None:
    request = _request(
        equity_allocation=Decimal("0.123456"),
        target_success_rate=Decimal("0.950000"),
        rate_min=Decimal("0.0001"),
        rate_max=Decimal("0.000200"),
        rate_step=Decimal("0.000100"),
        precision=Decimal("0.000100"),
        initial_wealth=Decimal("1000000000000.00"),
    )
    assert request.rate_min == Decimal("0.0001")
    assert request.initial_wealth == Decimal("1000000000000.00")

    invalid = [
        ("equity_allocation", Decimal("0.1234567")),
        ("target_success_rate", Decimal("0.9500001")),
        ("rate_min", Decimal("0.00001")),
        ("rate_max", Decimal("0.0600001")),
        ("rate_step", Decimal("0.00001")),
        ("rate_step", Decimal("0.0001001")),
        ("precision", Decimal("0.0010001")),
        ("initial_wealth", Decimal("1000000000000.01")),
        ("initial_wealth", Decimal("100.001")),
    ]
    for field, value in invalid:
        with pytest.raises(ValidationError):
            _request(**{field: value})


def test_shutdown_cancels_queued_and_running_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def fake(
        request: SwrCurveRequest,
        data_dir: str,
        criterion: SwrCriterion,
        rate: Decimal,
    ) -> _SimulationOutcome:
        calls.append(request.horizon_years)
        if request.horizon_years == 10:
            started.set()
            assert release.wait(timeout=5.0)
        return _SimulationOutcome(1, 1, (Decimal("1"),))

    service = OptimizationService(max_workers=1)
    monkeypatch.setattr(opt, "_run_simulation", fake)
    try:
        running = service.submit(
            _request(
                horizon_years=10,
                rate_min=Decimal("0.03"),
                rate_max=Decimal("0.04"),
                rate_step=Decimal("0.01"),
            ),
            "data",
        )
        assert started.wait(timeout=2.0)
        queued = service.submit(_request(horizon_years=20), "data")

        queued_state = service.get_state(queued.job_id)
        assert queued_state is not None
        assert queued_state.status == ExecutionStatus.QUEUED

        service.shutdown(wait=False)

        cancelled_state = service.get_state(queued.job_id)
        assert cancelled_state is not None
        assert cancelled_state.status == ExecutionStatus.CANCELLED
        assert service.get_result(queued.job_id) is None
        queued_record = service._jobs.get(queued.job_id)
        assert queued_record is not None
        assert queued_record.future is not None
        assert queued_record.future.cancelled()

        running_state = service.get_state(running.job_id)
        assert running_state is not None
        assert running_state.status == ExecutionStatus.CANCELLING

        release.set()
        final = service._wait_for_terminal(running.job_id, timeout=2.0)
        assert final is not None
        assert final.status == ExecutionStatus.CANCELLED
        assert calls == [10]
    finally:
        release.set()
        service.shutdown(wait=True)
