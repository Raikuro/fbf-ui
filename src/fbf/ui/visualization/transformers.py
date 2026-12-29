"""Transformers mapping run results to ChartSpecDTO view models."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fbf.ui import __version__ as ui_version
from fbf.ui.orchestration.optimization_service import (
    SwrCriterion,
    SwrCurveResultDTO,
)
from fbf.ui.orchestration.run_service import (
    CohortGridDTO,
    ResultStatisticsDTO,
    RunDTO,
)
from fbf.ui.percentiles import linear_percentile
from fbf.ui.visualization.models import (
    ChartDatasetDTO,
    ChartSpecDTO,
    ReproducibilityEnvelopeDTO,
    SummaryCardDTO,
    SummaryCardEntryDTO,
    TerminalWealthPercentilesDTO,
)

_DEPLETION_COLOR = "#38bdf8"
_PRESERVATION_COLOR = "#22c55e"
_HISTOGRAM_BINS = 20


class ResultVisualizationTransformer:
    """Transforms run results into chart specifications."""

    def _make_envelope(self, run: RunDTO | None) -> ReproducibilityEnvelopeDTO:
        if run is None:
            return ReproducibilityEnvelopeDTO(
                core_version="", ui_version=ui_version
            )
        return ReproducibilityEnvelopeDTO(
            core_version=run.core_version,
            ui_version=ui_version,
            definition_hash=run.definition_hash,
            data_hash=run.data_hash,
            finished_at=run.finished_at,
        )

    def build_empty_cohort_chart(
        self,
        title: str = "Cohort Analysis",
        run: RunDTO | None = None,
    ) -> ChartSpecDTO:
        """Construct an initial empty cohort chart specification."""
        return ChartSpecDTO(
            chart_type="heatmap",
            title=title,
            x_axis_label="Start Year",
            y_axis_label="Horizon (Years)",
            labels=[],
            datasets=[],
            reproducibility=self._make_envelope(run),
        )

    def build_cohort_heatmap(
        self,
        grid: CohortGridDTO,
        run: RunDTO | None = None,
        title: str = "Cohort × Horizon Heatmap",
    ) -> ChartSpecDTO:
        """Transform a cohort × horizon grid into a heatmap chart specification.

        Each dataset represents one horizon. Cells contain ``value`` as ``1``
        for success, ``0`` for failure, and ``None`` when there is no data,
        with a ``tooltip`` string. Empty input produces an empty chart.
        """
        if not grid.cohorts or not grid.horizons:
            return self.build_empty_cohort_chart(
                title=title, run=run
            )

        year_labels = [
            cohort[:4] if len(cohort) >= 4 else cohort
            for cohort in grid.cohorts
        ]

        datasets: list[ChartDatasetDTO] = []
        n_cohorts = len(grid.cohorts)
        for h_idx, horizon in enumerate(grid.horizons):
            success_row = [grid.grid.success[r][h_idx] for r in range(n_cohorts)]
            fm_row = [grid.grid.failure_month[r][h_idx] for r in range(n_cohorts)]
            tw_row = [grid.grid.terminal_wealth[r][h_idx] for r in range(n_cohorts)]

            data: list[dict[str, object]] = []
            for c_idx in range(n_cohorts):
                success_value = success_row[c_idx]
                if success_value is None:
                    data.append(
                        {
                            "value": None,
                            "tooltip": f"{year_labels[c_idx]} | {horizon}y | No data",
                        }
                    )
                    continue
                value = 1 if success_value else 0
                fm = fm_row[c_idx]
                tw = tw_row[c_idx]
                fm_str = str(fm) if fm is not None else "N/A"
                tw_str = f"{tw:,.0f}" if tw is not None else "N/A"
                tooltip = (
                    f"{year_labels[c_idx]} | {horizon}y | "
                    f"{'✓' if value else '✗'} | "
                    f"Failure Mo: {fm_str} | Wealth: {tw_str}"
                )
                data.append({"value": value, "tooltip": tooltip})

            datasets.append(
                ChartDatasetDTO(
                    label=f"{horizon}y",
                    data=data,
                    border_color=None,
                    background_color=None,
                )
            )

        return ChartSpecDTO(
            chart_type="heatmap",
            title=title,
            x_axis_label="Start Year",
            y_axis_label="Horizon (Years)",
            labels=year_labels,
            datasets=datasets,
            reproducibility=self._make_envelope(run),
        )

    def build_swr_curve_chart(
        self,
        withdrawal_rates: list[float],
        success_rates: list[float],
        title: str = "Safe Withdrawal Rate Sensitivity",
    ) -> ChartSpecDTO:
        """Transform SWR sweep data into a line chart specification."""
        dataset = ChartDatasetDTO(
            label="Success Rate (%)",
            data=list(zip(withdrawal_rates, success_rates, strict=False)),
            border_color="#38bdf8",
        )
        return ChartSpecDTO(
            chart_type="line",
            title=title,
            x_axis_label="Withdrawal Rate (%)",
            y_axis_label="Success Rate (%)",
            labels=[f"{rate:.2f}%" for rate in withdrawal_rates],
            datasets=[dataset],
            reproducibility=self._make_envelope(None),
        )

    def build_wealth_distribution_chart(
        self,
        statistics: ResultStatisticsDTO,
        run: RunDTO | None = None,
        title: str = "Terminal Wealth Distribution",
    ) -> ChartSpecDTO:
        """Transform terminal wealth statistics into a bar chart specification."""
        tw = statistics.terminal_wealth
        labels = ["Min", "P10", "P25", "Median", "P75", "P90", "Max"]
        values = [tw.min, tw.p10, tw.p25, tw.median, tw.p75, tw.p90, tw.max]
        dataset = ChartDatasetDTO(
            label="Terminal Wealth",
            data=values,
            border_color="#38bdf8",
            background_color="rgba(56, 189, 248, 0.5)",
        )
        return ChartSpecDTO(
            chart_type="bar",
            title=title,
            x_axis_label="Percentile",
            y_axis_label="Terminal Wealth",
            labels=labels,
            datasets=[dataset],
            reproducibility=self._make_envelope(run),
        )

    def build_failure_timeline_chart(
        self,
        statistics: ResultStatisticsDTO,
        run: RunDTO | None = None,
        title: str = "Failure Timeline",
    ) -> ChartSpecDTO:
        """Transform failure-month histogram into a bar chart specification."""
        buckets = statistics.failure_months.histogram
        if not buckets:
            return ChartSpecDTO(
                chart_type="bar",
                title=title,
                x_axis_label="Failure Month",
                y_axis_label="Count",
                labels=["No Failures"],
                datasets=[
                    ChartDatasetDTO(
                        label="Failures",
                        data=[0],
                        border_color="#ef4444",
                        background_color="rgba(239, 68, 68, 0.5)",
                    )
                ],
                reproducibility=self._make_envelope(run),
            )

        labels = [f"Month {b.month}" for b in buckets]
        values = [b.count for b in buckets]
        dataset = ChartDatasetDTO(
            label="Failures",
            data=values,
            border_color="#ef4444",
            background_color="rgba(239, 68, 68, 0.5)",
        )
        return ChartSpecDTO(
            chart_type="bar",
            title=title,
            x_axis_label="Failure Month",
            y_axis_label="Count",
            labels=labels,
            datasets=[dataset],
            reproducibility=self._make_envelope(run),
        )

    def build_swr_comparison_chart(
        self,
        result: SwrCurveResultDTO,
        run: RunDTO | None = None,
        title: str = "SWR Sensitivity Comparison",
    ) -> ChartSpecDTO:
        """Transform an SWR curve result into a two-criterion line chart."""
        labels = [
            f"{_to_percent(point.withdrawal_rate):.2f}%" for point in result.points
        ]
        datasets: list[ChartDatasetDTO] = [
            ChartDatasetDTO(
                label="Capital not depleted",
                data=[
                    {
                        "x": _to_percent(point.withdrawal_rate),
                        "y": _to_percent(point.depletion_success_rate),
                        "success_count": point.depletion_success_count,
                        "total": point.total_cohorts,
                    }
                    for point in result.points
                ],
                border_color=_DEPLETION_COLOR,
            ),
            ChartDatasetDTO(
                label="Capital preserved",
                data=[
                    {
                        "x": _to_percent(point.withdrawal_rate),
                        "y": _to_percent(point.preservation_success_rate),
                        "success_count": point.preservation_success_count,
                        "total": point.total_cohorts,
                    }
                    for point in result.points
                ],
                border_color=_PRESERVATION_COLOR,
            ),
        ]
        for solution in result.solutions:
            if solution.withdrawal_rate is None:
                continue
            if solution.criterion is SwrCriterion.DEPLETION:
                label = "Maximum rate (not depleted)"
                color = _DEPLETION_COLOR
            else:
                label = "Maximum rate (preserved)"
                color = _PRESERVATION_COLOR
            y_value = (
                None
                if solution.success_rate is None
                else _to_percent(solution.success_rate)
            )
            datasets.append(
                ChartDatasetDTO(
                    label=label,
                    data=[
                        {
                            "x": _to_percent(solution.withdrawal_rate),
                            "y": y_value,
                        }
                    ],
                    border_color=color,
                )
            )
        return ChartSpecDTO(
            chart_type="line",
            title=title,
            x_axis_label="Withdrawal Rate (%)",
            y_axis_label="Success Rate (%)",
            labels=labels,
            datasets=datasets,
            reproducibility=self._make_envelope(run),
        )

    def build_terminal_wealth_histogram(
        self,
        wealth: tuple[float, ...],
        run: RunDTO | None = None,
        title: str = "Terminal Wealth Distribution",
    ) -> ChartSpecDTO:
        """Build a histogram of cohort terminal wealth with fixed-width bins."""
        values = tuple(float(value) for value in wealth)
        if not values:
            return ChartSpecDTO(
                chart_type="bar",
                title=title,
                x_axis_label="Terminal Wealth (real EUR)",
                y_axis_label="Cohorts",
                labels=[],
                datasets=[
                    ChartDatasetDTO(
                        label="Cohorts",
                        data=[],
                        border_color=_DEPLETION_COLOR,
                        background_color="rgba(56, 189, 248, 0.5)",
                    )
                ],
                reproducibility=self._make_envelope(run),
            )

        ordered = sorted(values)
        upper_limit = linear_percentile(ordered, 0.95)
        if upper_limit == 0:
            zero_count = sum(value == 0 for value in values)
            zero_data: list[dict[str, object]] = [
                {
                    "lower": 0.0,
                    "upper": 0.0,
                    "count": zero_count,
                    "share": zero_count / len(values),
                }
            ]
            zero_labels = ["0"]
            positive_count = len(values) - zero_count
            if positive_count:
                zero_data.append(
                    {
                        "lower": 0.0,
                        "upper": None,
                        "count": positive_count,
                        "share": positive_count / len(values),
                    }
                )
                zero_labels.append("> 0")
            return ChartSpecDTO(
                chart_type="bar",
                title=title,
                x_axis_label="Terminal Wealth (real EUR)",
                y_axis_label="Cohorts",
                labels=zero_labels,
                datasets=[
                    ChartDatasetDTO(
                        label="Cohorts",
                        data=zero_data,
                        border_color=_DEPLETION_COLOR,
                        background_color="rgba(56, 189, 248, 0.5)",
                    )
                ],
                reproducibility=self._make_envelope(run),
            )

        width = upper_limit / _HISTOGRAM_BINS
        counts = [0] * (_HISTOGRAM_BINS + 1)
        for value in values:
            if value >= upper_limit:
                index = _HISTOGRAM_BINS
            else:
                index = min(int(value / width), _HISTOGRAM_BINS - 1)
            counts[index] += 1

        total = len(values)
        divisor, suffix = _wealth_scale(upper_limit)
        decimals = max(1, math.ceil(-math.log10(width / divisor)) + 1)
        data: list[dict[str, object]] = []
        labels: list[str] = []
        for index in range(_HISTOGRAM_BINS):
            lower = index * width
            upper = (index + 1) * width
            count = counts[index]
            data.append(
                {
                    "lower": lower,
                    "upper": upper,
                    "count": count,
                    "share": count / total,
                }
            )
            labels.append(
                f"{_format_wealth(lower, divisor, suffix, decimals)}–"
                f"{_format_wealth(upper, divisor, suffix, decimals)}"
            )

        open_count = counts[_HISTOGRAM_BINS]
        data.append(
            {
                "lower": upper_limit,
                "upper": None,
                "count": open_count,
                "share": open_count / total,
            }
        )
        labels.append(
            f"≥ {_format_wealth(upper_limit, divisor, suffix, decimals)}"
        )

        return ChartSpecDTO(
            chart_type="bar",
            title=title,
            x_axis_label="Terminal Wealth (real EUR)",
            y_axis_label="Cohorts",
            labels=labels,
            datasets=[
                ChartDatasetDTO(
                    label="Cohorts",
                    data=data,
                    border_color=_DEPLETION_COLOR,
                    background_color="rgba(56, 189, 248, 0.5)",
                )
            ],
            reproducibility=self._make_envelope(run),
        )

    def terminal_wealth_percentiles(
        self,
        wealth: Sequence[float],
    ) -> TerminalWealthPercentilesDTO:
        """Compute P10, P50, and P90 with linear interpolation."""
        ordered = sorted(float(value) for value in wealth)
        if not ordered:
            return TerminalWealthPercentilesDTO(p10=0.0, p50=0.0, p90=0.0)
        return TerminalWealthPercentilesDTO(
            p10=linear_percentile(ordered, 0.10),
            p50=linear_percentile(ordered, 0.50),
            p90=linear_percentile(ordered, 0.90),
        )

    def build_summary_card(
        self,
        statistics: ResultStatisticsDTO,
        summary: SummaryCardDTO | None = None,
        title: str = "Result Summary",
    ) -> SummaryCardDTO:
        """Transform statistics and summary DTOs into a summary card specification."""
        del summary
        entries = [
            SummaryCardEntryDTO(
                key="total_units",
                label="Total Simulation Units",
                value=str(statistics.total_units),
            ),
            SummaryCardEntryDTO(
                key="success_count",
                label="Successful Runs",
                value=str(statistics.success_count),
            ),
            SummaryCardEntryDTO(
                key="failure_count",
                label="Failed Runs",
                value=str(statistics.failure_count),
            ),
            SummaryCardEntryDTO(
                key="median_wealth",
                label="Median Terminal Wealth",
                value=f"{statistics.terminal_wealth.median:,.2f}",
            ),
            SummaryCardEntryDTO(
                key="mean_wealth",
                label="Mean Terminal Wealth",
                value=f"{statistics.terminal_wealth.mean:,.2f}",
            ),
            SummaryCardEntryDTO(
                key="max_drawdown_median",
                label="Median Max Drawdown",
                value=(
                    f"{statistics.max_drawdown.median:.2%}"
                    if statistics.max_drawdown.median is not None
                    else "N/A"
                ),
            ),
        ]
        return SummaryCardDTO(title=title, entries=entries)


def _wealth_scale(upper_limit: float) -> tuple[float, str]:
    """Choose a display divisor and suffix for the histogram labels."""
    if upper_limit >= 1_000_000:
        return 1_000_000, "M"
    if upper_limit >= 1_000:
        return 1_000, "K"
    return 1, ""


def _format_wealth(
    value: float, divisor: float, suffix: str, decimals: int = 1
) -> str:
    if value < 1_000:
        return f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    formatted = f"{value / divisor:.{decimals}f}".rstrip("0").rstrip(".")
    return f"{formatted}{suffix}"


def _to_percent(value: float) -> float:
    return round(value * 100, 10)
