"""Transformers mapping fbf-core execution results to ChartSpecDTO view models."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fbf.core import __version__ as core_version

from fbf.ui import __version__ as ui_version
from fbf.ui.orchestration.optimization_service import (
    SwrCriterion,
    SwrCurveResultDTO,
)
from fbf.ui.orchestration.persistence_service import (
    CohortGridDTO,
    ResultStatisticsDTO,
    TrajectoryDTO,
)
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
    """Transforms raw Core execution results into chart specifications."""

    def _make_envelope(self) -> ReproducibilityEnvelopeDTO:
        return ReproducibilityEnvelopeDTO(
            core_version=core_version,
            ui_version=ui_version,
            execution_mode="FAST",
        )

    def build_empty_cohort_chart(self, title: str = "Cohort Analysis") -> ChartSpecDTO:
        """Construct an initial empty cohort chart specification."""
        return ChartSpecDTO(
            chart_type="heatmap",
            title=title,
            x_axis_label="Start Year",
            y_axis_label="Horizon (Years)",
            labels=[],
            datasets=[],
            reproducibility=self._make_envelope(),
        )

    def build_cohort_heatmap(
        self,
        grid: CohortGridDTO,
        title: str = "Cohort × Horizon Heatmap",
    ) -> ChartSpecDTO:
        """Transform a cohort × horizon grid into a heatmap chart specification.

        The heatmap encodes success/failure as integer values (1/0) with
        tooltip metadata embedded in each cell.  Each dataset represents
        one horizon, with data as a list of cell dicts containing:

        - ``value``: ``1`` for success, ``0`` for failure
        - ``tooltip``: human-readable hover string

        Handles empty input deterministically — an empty grid produces an
        empty chart with no datasets.
        """
        if not grid.cohorts or not grid.horizons:
            return self.build_empty_cohort_chart(title=title)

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
                success_val = 1 if success_row[c_idx] else 0
                fm = fm_row[c_idx]
                tw = tw_row[c_idx]
                fm_str = str(fm) if fm is not None else "N/A"
                tw_str = f"{tw:,.0f}" if tw is not None else "N/A"
                tooltip = (
                    f"{year_labels[c_idx]} | {horizon}y | "
                    f"{'✓' if success_val else '✗'} | "
                    f"Failure Mo: {fm_str} | Wealth: {tw_str}"
                )
                data.append({"value": success_val, "tooltip": tooltip})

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
            reproducibility=self._make_envelope(),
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
            reproducibility=self._make_envelope(),
        )

    def build_wealth_distribution_chart(
        self,
        statistics: ResultStatisticsDTO,
        title: str = "Terminal Wealth Distribution",
    ) -> ChartSpecDTO:
        """Transform terminal wealth statistics into a bar chart specification.

        Displays the seven percentile statistics (min, p10, p25, median, p75, p90,
        max) as labeled bars.
        """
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
            reproducibility=self._make_envelope(),
        )

    def build_failure_timeline_chart(
        self,
        statistics: ResultStatisticsDTO,
        title: str = "Failure Timeline",
    ) -> ChartSpecDTO:
        """Transform failure-month histogram into a bar chart specification.

        When no failures exist, returns a chart with empty data and an
        appropriate zero-failure label.
        """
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
                reproducibility=self._make_envelope(),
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
            reproducibility=self._make_envelope(),
        )

    def build_trajectory_chart(
        self,
        trajectory: TrajectoryDTO,
        title: str = "Portfolio Trajectory",
    ) -> ChartSpecDTO:
        """Transform percentile-banded trajectory into a multi-line chart.

        Each percentile series (e.g. P10, P25, P50, P75, P90) becomes a
        separate dataset with month labels on the x-axis.
        """
        _COLORS: dict[str, str] = {
            "p10": "#ef4444",
            "p25": "#f97316",
            "p50": "#38bdf8",
            "p75": "#22c55e",
            "p90": "#a855f7",
        }
        _FALLBACK_COLORS = ["#6b7280", "#06b6d4", "#eab308", "#ec4899", "#14b8a6"]

        datasets = []
        for idx, pctl in enumerate(trajectory.percentiles):
            key = f"p{pctl:.0f}"
            color = _COLORS.get(key, _FALLBACK_COLORS[idx % len(_FALLBACK_COLORS)])
            datasets.append(
                ChartDatasetDTO(
                    label=f"P{pctl:.0f}",
                    data=trajectory.series.get(key, []),
                    border_color=color,
                )
            )

        labels = [str(m) for m in trajectory.months]
        return ChartSpecDTO(
            chart_type="line",
            title=title,
            x_axis_label="Month",
            y_axis_label="Portfolio Value",
            labels=labels,
            datasets=datasets,
            reproducibility=self._make_envelope(),
        )

    def build_swr_comparison_chart(
        self,
        result: SwrCurveResultDTO,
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
            reproducibility=self._make_envelope(),
        )

    def build_terminal_wealth_histogram(
        self,
        wealth: tuple[float, ...],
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
                reproducibility=self._make_envelope(),
            )

        ordered = sorted(values)
        upper_limit = _linear_percentile(ordered, 0.95)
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
                reproducibility=self._make_envelope(),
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
            reproducibility=self._make_envelope(),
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
            p10=_linear_percentile(ordered, 0.10),
            p50=_linear_percentile(ordered, 0.50),
            p90=_linear_percentile(ordered, 0.90),
        )

    def build_summary_card(
        self,
        statistics: ResultStatisticsDTO,
        summary: SummaryCardDTO | None = None,
        title: str = "Result Summary",
    ) -> SummaryCardDTO:
        """Transform statistics and summary DTOs into a summary card specification.

        The card displays key aggregate metrics derived directly from the
        pre-computed DTOs.  No calculations are performed — values are
        formatted and mapped into presentation-oriented entries.
        """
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


def _linear_percentile(ordered: Sequence[float], fraction: float) -> float:
    """Return a percentile using linear interpolation at (n - 1) * p."""
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * fraction
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    if lower_index == upper_index:
        return float(ordered[lower_index])
    weight = position - lower_index
    lower_value = float(ordered[lower_index])
    upper_value = float(ordered[upper_index])
    return lower_value + (upper_value - lower_value) * weight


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
