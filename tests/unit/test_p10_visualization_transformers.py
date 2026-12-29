"""P10 tests: visualization transformers for results dashboard."""

from __future__ import annotations

from fbf.ui.orchestration.run_service import (
    FailureMonthBucketDTO,
    FailureMonthsHistogramDTO,
    MaxDrawdownStatsDTO,
    ResultStatisticsDTO,
    RunDTO,
    TerminalWealthStatsDTO,
)
from fbf.ui.visualization import ResultVisualizationTransformer
from fbf.ui.visualization.models import SummaryCardDTO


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


def _make_statistics(
    total_units: int = 100,
    success_count: int = 85,
    failure_count: int = 15,
    terminal_wealth: TerminalWealthStatsDTO | None = None,
    failure_months: FailureMonthsHistogramDTO | None = None,
    max_drawdown: MaxDrawdownStatsDTO | None = None,
) -> ResultStatisticsDTO:
    if terminal_wealth is None:
        terminal_wealth = TerminalWealthStatsDTO(
            min=45000.0,
            p10=48000.0,
            p25=52000.0,
            median=60000.0,
            p75=68000.0,
            p90=72000.0,
            max=80000.0,
            mean=59500.0,
        )
    if failure_months is None:
        failure_months = FailureMonthsHistogramDTO(
            histogram=[
                FailureMonthBucketDTO(month=24, count=5),
                FailureMonthBucketDTO(month=36, count=7),
                FailureMonthBucketDTO(month=48, count=3),
            ]
        )
    if max_drawdown is None:
        max_drawdown = MaxDrawdownStatsDTO(
            min=0.02, max=0.35, mean=0.12, median=0.10
        )
    return ResultStatisticsDTO(
        run_id="r1",
        configuration_index=0,
        total_units=total_units,
        success_count=success_count,
        failure_count=failure_count,
        terminal_wealth=terminal_wealth,
        failure_months=failure_months,
        max_drawdown=max_drawdown,
    )


class TestWealthDistributionChart:
    def test_chart_structure(self) -> None:
        chart = ResultVisualizationTransformer().build_wealth_distribution_chart(
            _make_statistics()
        )
        assert chart.chart_type == "bar"
        assert chart.labels == ["Min", "P10", "P25", "Median", "P75", "P90", "Max"]
        assert chart.datasets[0].label == "Terminal Wealth"
        assert chart.datasets[0].data == [
            45000.0,
            48000.0,
            52000.0,
            60000.0,
            68000.0,
            72000.0,
            80000.0,
        ]

    def test_envelope_uses_run(self) -> None:
        run = _make_run()
        chart = ResultVisualizationTransformer().build_wealth_distribution_chart(
            _make_statistics(), run
        )
        assert chart.reproducibility is not None
        assert chart.reproducibility.core_version == run.core_version
        assert chart.reproducibility.definition_hash == run.definition_hash
        assert chart.reproducibility.data_hash == run.data_hash
        assert chart.reproducibility.finished_at == run.finished_at

    def test_custom_title(self) -> None:
        chart = ResultVisualizationTransformer().build_wealth_distribution_chart(
            _make_statistics(), title="My Wealth Chart"
        )
        assert chart.title == "My Wealth Chart"


class TestFailureTimelineChart:
    def test_labels_and_values(self) -> None:
        chart = ResultVisualizationTransformer().build_failure_timeline_chart(
            _make_statistics()
        )
        assert chart.chart_type == "bar"
        assert chart.labels == ["Month 24", "Month 36", "Month 48"]
        assert chart.datasets[0].data == [5, 7, 3]

    def test_no_failures(self) -> None:
        stats = _make_statistics(
            failure_count=0,
            failure_months=FailureMonthsHistogramDTO(histogram=[]),
        )
        chart = ResultVisualizationTransformer().build_failure_timeline_chart(
            stats
        )
        assert chart.labels == ["No Failures"]
        assert chart.datasets[0].data == [0]

    def test_envelope_uses_run(self) -> None:
        run = _make_run()
        chart = ResultVisualizationTransformer().build_failure_timeline_chart(
            _make_statistics(), run
        )
        assert chart.reproducibility is not None
        assert chart.reproducibility.definition_hash == run.definition_hash


class TestSummaryCard:
    def test_entries(self) -> None:
        card = ResultVisualizationTransformer().build_summary_card(
            _make_statistics()
        )
        assert isinstance(card, SummaryCardDTO)
        assert [entry.key for entry in card.entries] == [
            "total_units",
            "success_count",
            "failure_count",
            "median_wealth",
            "mean_wealth",
            "max_drawdown_median",
        ]
        assert card.entries[3].value == "60,000.00"
        assert card.entries[5].value == "10.00%"

    def test_unavailable_drawdown(self) -> None:
        stats = _make_statistics(
            max_drawdown=MaxDrawdownStatsDTO(
                min=None, max=None, mean=None, median=None
            )
        )
        card = ResultVisualizationTransformer().build_summary_card(stats)
        assert card.entries[5].value == "N/A"

    def test_custom_title(self) -> None:
        card = ResultVisualizationTransformer().build_summary_card(
            _make_statistics(), title="My Card"
        )
        assert card.title == "My Card"


def test_build_empty_cohort_chart() -> None:
    chart = ResultVisualizationTransformer().build_empty_cohort_chart(
        "Test Cohort Chart", _make_run()
    )
    assert chart.chart_type == "heatmap"
    assert chart.title == "Test Cohort Chart"
    assert chart.reproducibility is not None
    assert chart.reproducibility.core_version == "0.1.0"


def test_build_swr_curve_chart() -> None:
    chart = ResultVisualizationTransformer().build_swr_curve_chart(
        [3.0, 3.5, 4.0], [100.0, 98.5, 92.0], "SWR Test"
    )
    assert chart.chart_type == "line"
    assert chart.labels == ["3.00%", "3.50%", "4.00%"]
    assert chart.datasets[0].label == "Success Rate (%)"
