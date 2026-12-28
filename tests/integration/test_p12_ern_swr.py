"""P12 integration test: SWR optimization on the real ERN dataset."""

from __future__ import annotations

from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import pytest

from fbf.ui.orchestration.execution_service import ExecutionStatus
from fbf.ui.orchestration.optimization_service import (
    OptimizationService,
    OptimizationStateDTO,
    SwrCriterion,
    SwrCurveRequest,
    SwrCurveResultDTO,
)

ERN_DATA_DIR = (
    Path(__file__).resolve().parents[2].parent / "fbf-core" / "data" / "inputs" / "ern"
)

pytestmark = pytest.mark.skipif(
    not ERN_DATA_DIR.is_dir(),
    reason="ERN dataset is not available in the sibling fbf-core checkout",
)


@pytest.fixture(scope="module")
def ern_run() -> Generator[
    tuple[OptimizationService, str, SwrCurveResultDTO | None, OptimizationStateDTO]
]:
    service = OptimizationService(max_workers=1)
    request = SwrCurveRequest(
        equity_allocation=Decimal("1"),
        horizon_years=30,
        rate_step=Decimal("0.01"),
    )
    state = service.submit(request, str(ERN_DATA_DIR))
    final = service._wait_for_terminal(state.job_id, timeout=300.0)
    assert final is not None
    result = service.get_result(state.job_id)
    try:
        yield service, state.job_id, result, final
    finally:
        service.shutdown(wait=True)


def test_ern_swr_curve_and_solutions(
    ern_run: tuple[
        OptimizationService,
        str,
        SwrCurveResultDTO | None,
        OptimizationStateDTO,
    ],
) -> None:
    _, _, result, final = ern_run

    assert final.status == ExecutionStatus.COMPLETED, final.error_message
    assert final.phase == "done"
    assert result is not None

    assert [point.withdrawal_rate for point in result.points] == [
        0.03,
        0.04,
        0.05,
        0.06,
    ]
    point_at_four = next(
        point for point in result.points if point.withdrawal_rate == pytest.approx(0.04)
    )
    assert point_at_four.total_cohorts == 2099
    assert point_at_four.depletion_success_count == 2060
    assert point_at_four.preservation_success_count == 1778

    assert [solution.criterion for solution in result.solutions] == [
        SwrCriterion.DEPLETION,
        SwrCriterion.PRESERVATION,
    ]
    depletion, preservation = result.solutions
    assert depletion.status == "found"
    assert depletion.withdrawal_rate is not None
    assert depletion.withdrawal_rate == pytest.approx(0.0430, abs=0.0015)
    assert preservation.status == "found"
    assert preservation.withdrawal_rate is not None
    assert preservation.withdrawal_rate == pytest.approx(0.0325, abs=0.0015)
