"""Transformers mapping run results to ChartSpecDTO view models."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fbf.ui import __version__ as ui_version
from fbf.ui.orchestration.optimization_service import (
    SwrCriterion,
    SwrCurveResultDTO,
)
from fbf.ui.orchestration.run_service import RunDTO
from fbf.ui.percentiles import linear_percentile
from fbf.ui.visualization.models import (
    ChartDatasetDTO,
    ChartSpecDTO,
    ReproducibilityEnvelopeDTO,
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
