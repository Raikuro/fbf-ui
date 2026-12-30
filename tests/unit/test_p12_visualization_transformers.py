"""P12 tests: SWR comparison charts and terminal wealth distributions."""

from __future__ import annotations

import math

import pytest

from fbf.ui.orchestration.optimization_service import (
    SwrCriterion,
    SwrCurvePointDTO,
    SwrCurveResultDTO,
    SwrSolutionDTO,
)
from fbf.ui.orchestration.run_service import RunDTO
from fbf.ui.visualization import (
    ResultVisualizationTransformer,
    TerminalWealthPercentilesDTO,
)


def _make_result() -> SwrCurveResultDTO:
    return SwrCurveResultDTO(
        run_id="job-1",
        equity_allocation=1.0,
        horizon_years=30,
        initial_wealth=1_000_000.0,
        target_success_rate=0.95,
        precision=0.001,
        points=[
            SwrCurvePointDTO(
                withdrawal_rate=0.03,
                total_cohorts=10,
                depletion_success_count=10,
                preservation_success_count=8,
                depletion_success_rate=1.0,
                preservation_success_rate=0.8,
            ),
            SwrCurvePointDTO(
                withdrawal_rate=0.0325,
                total_cohorts=10,
                depletion_success_count=7,
                preservation_success_count=4,
                depletion_success_rate=0.7,
                preservation_success_rate=0.4,
            ),
            SwrCurvePointDTO(
                withdrawal_rate=0.04,
                total_cohorts=10,
                depletion_success_count=2,
                preservation_success_count=1,
                depletion_success_rate=0.2,
                preservation_success_rate=0.1,
            ),
        ],
        solutions=[
            SwrSolutionDTO(
                criterion=SwrCriterion.DEPLETION,
                status="found",
                withdrawal_rate=0.035,
                success_rate=0.9,
            ),
            SwrSolutionDTO(
                criterion=SwrCriterion.PRESERVATION,
                status="found",
                withdrawal_rate=0.0325,
                success_rate=0.4,
            ),
            SwrSolutionDTO(
                criterion=SwrCriterion.DEPLETION,
                status="none",
                withdrawal_rate=None,
                success_rate=None,
            ),
        ],
    )


def _make_run() -> RunDTO:
    return RunDTO(
        uuid="r1",
        study_name="Test",
        state="completed",
        units=100,
        batches_total=1,
        batches_completed=1,
        progress_percentage=100.0,
        definition_hash="d" * 64,
        data_hash="e" * 64,
        core_version="0.1.0",
        created_at="2026-01-01T00:00:00+00:00",
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:01:00+00:00",
        error=None,
    )


def test_swr_comparison_chart_structure() -> None:
    chart = ResultVisualizationTransformer().build_swr_comparison_chart(
        _make_result()
    )

    assert chart.chart_type == "line"
    assert chart.x_axis_label == "Withdrawal Rate (%)"
    assert chart.y_axis_label == "Success Rate (%)"
    assert chart.labels == ["3.00%", "3.25%", "4.00%"]
    assert chart.reproducibility is not None

    assert [dataset.label for dataset in chart.datasets] == [
        "Capital not depleted",
        "Capital preserved",
        "Maximum rate (not depleted)",
        "Maximum rate (preserved)",
    ]
    assert chart.datasets[0].border_color == "#38bdf8"
    assert chart.datasets[1].border_color == "#22c55e"
    assert chart.datasets[2].border_color == "#38bdf8"
    assert chart.datasets[3].border_color == "#22c55e"

    first = chart.datasets[0].data
    assert first[0] == {
        "x": 3.0,
        "y": 100.0,
        "success_count": 10,
        "total": 10,
    }
    second = chart.datasets[1].data
    assert second[1] == {
        "x": 3.25,
        "y": 40.0,
        "success_count": 4,
        "total": 10,
    }
    assert chart.datasets[2].data == [{"x": 3.5, "y": 90.0}]
    assert chart.datasets[3].data == [{"x": 3.25, "y": 40.0}]


def test_envelope_has_the_identity_of_the_run() -> None:
    run = _make_run()
    transformer = ResultVisualizationTransformer()
    for chart in (
        transformer.build_swr_comparison_chart(_make_result(), run),
        transformer.build_terminal_wealth_histogram((1.0, 2.0), run),
    ):
        envelope = chart.reproducibility
        assert envelope is not None
        assert envelope.core_version == run.core_version
        assert envelope.definition_hash == run.definition_hash
        assert envelope.data_hash == run.data_hash
        assert envelope.finished_at == run.finished_at


def test_terminal_wealth_histogram_bins_and_labels() -> None:
    chart = ResultVisualizationTransformer().build_terminal_wealth_histogram(
        (9_800_000.0,)
    )

    assert chart.chart_type == "bar"
    assert chart.x_axis_label == "Terminal Wealth (real EUR)"
    assert chart.y_axis_label == "Cohorts"
    assert chart.reproducibility is not None
    data = chart.datasets[0].data
    assert len(data) == 21
    assert len(chart.labels) == 21
    assert chart.labels[0] == "0–0.49M"
    assert chart.labels[-1] == "≥ 9.8M"
    assert data[-1]["upper"] is None
    assert data[-1]["lower"] == pytest.approx(9_800_000.0)
    assert sum(item["count"] for item in data) == 1
    assert sum(item["share"] for item in data) == pytest.approx(1.0)
    assert data[-2]["count"] == 0
    assert data[-1]["count"] == 1


def test_terminal_wealth_histogram_counts_open_bin() -> None:
    wealth = (0.0, 0.0, 0.0, 100.0, 1_000.0)
    chart = ResultVisualizationTransformer().build_terminal_wealth_histogram(
        wealth
    )
    data = chart.datasets[0].data
    assert len(data) == 21
    assert sum(item["count"] for item in data) == len(wealth)
    assert data[-1]["count"] == 1
    assert math.isclose(sum(item["share"] for item in data), 1.0)

    boundary = ResultVisualizationTransformer().build_terminal_wealth_histogram(
        (0.0, 100.0, 100.0, 100.0, 100.0)
    )
    assert boundary.labels[-1] == "≥ 100"
    assert boundary.datasets[0].data[-1]["count"] == 4
    assert data[-1]["count"] == 1


def test_terminal_wealth_histogram_all_equal() -> None:
    chart = ResultVisualizationTransformer().build_terminal_wealth_histogram(
        (1_000.0, 1_000.0, 1_000.0)
    )
    data = chart.datasets[0].data
    assert sum(item["count"] for item in data) == 3
    assert sum(item["share"] for item in data) == pytest.approx(1.0)
    assert len(set(chart.labels)) == len(chart.labels)


def test_terminal_wealth_histogram_all_zero_and_empty() -> None:
    transformer = ResultVisualizationTransformer()
    chart = transformer.build_terminal_wealth_histogram((0.0, 0.0, 0.0, 0.0))
    data = chart.datasets[0].data
    assert len(data) == 1
    assert chart.labels == ["0"]
    assert sum(item["count"] for item in data) == 4

    mixed = transformer.build_terminal_wealth_histogram((0.0,) * 99 + (50.0,))
    assert mixed.labels == ["0", "> 0"]
    assert [item["count"] for item in mixed.datasets[0].data] == [99, 1]

    empty = transformer.build_terminal_wealth_histogram(())
    assert empty.chart_type == "bar"
    assert empty.datasets[0].data == []


def test_terminal_wealth_percentiles_linear_interpolation() -> None:
    transformer = ResultVisualizationTransformer()
    result = transformer.terminal_wealth_percentiles((0.0, 10.0, 20.0, 30.0, 40.0))
    assert isinstance(result, TerminalWealthPercentilesDTO)
    assert result.p10 == pytest.approx(4.0)
    assert result.p50 == pytest.approx(20.0)
    assert result.p90 == pytest.approx(36.0)

    single = transformer.terminal_wealth_percentiles((42.0,))
    assert single.p10 == single.p50 == single.p90 == 42.0

    empty = transformer.terminal_wealth_percentiles(())
    assert empty.p10 == empty.p50 == empty.p90 == 0.0
