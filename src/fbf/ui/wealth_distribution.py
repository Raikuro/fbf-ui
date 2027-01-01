"""Histogram and percentiles of the terminal wealth of the cohorts."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel

from fbf.ui.percentiles import linear_percentile

_BINS = 20


class WealthBinDTO(BaseModel):
    """Cohorts whose terminal wealth is in one interval. ``upper`` is None in the open one."""

    label: str
    lower: float
    upper: float | None
    count: int
    share: float


class WealthPercentilesDTO(BaseModel):
    """Linear-interpolated percentiles of terminal wealth."""

    p10: float
    p50: float
    p90: float


def wealth_percentiles(wealth: Sequence[float]) -> WealthPercentilesDTO:
    """Return P10, P50, and P90, which are 0 without cohorts."""
    ordered = sorted(wealth)
    return WealthPercentilesDTO(
        p10=linear_percentile(ordered, 0.10),
        p50=linear_percentile(ordered, 0.50),
        p90=linear_percentile(ordered, 0.90),
    )


def wealth_histogram(wealth: Sequence[float]) -> list[WealthBinDTO]:
    """Return 20 equal bins up to P95, and an open one from there.

    When P95 is 0 there is one bin for 0, and another for the rest if there is any.
    """
    total = len(wealth)
    if not total:
        return []

    def wealth_bin(label: str, lower: float, upper: float | None, count: int) -> WealthBinDTO:
        return WealthBinDTO(
            label=label, lower=lower, upper=upper, count=count, share=count / total
        )

    limit = linear_percentile(sorted(wealth), 0.95)
    if limit == 0:
        zeros = sum(value == 0 for value in wealth)
        bins = [wealth_bin("0", 0.0, 0.0, zeros)]
        if zeros < total:
            bins.append(wealth_bin("> 0", 0.0, None, total - zeros))
        return bins

    width = limit / _BINS
    counts = [0] * (_BINS + 1)
    for value in wealth:
        counts[_BINS if value >= limit else min(int(value / width), _BINS - 1)] += 1

    divisor, suffix = _scale(limit)
    decimals = max(1, math.ceil(-math.log10(width / divisor)) + 1)

    def text(value: float) -> str:
        scaled, unit = (value, "") if value < 1_000 else (value / divisor, suffix)
        return f"{scaled:.{decimals}f}".rstrip("0").rstrip(".") + unit

    edges = [index * width for index in range(_BINS + 1)]
    bins = [
        wealth_bin(f"{text(lower)}–{text(upper)}", lower, upper, count)
        for lower, upper, count in zip(edges, edges[1:], counts, strict=False)
    ]
    bins.append(wealth_bin(f"≥ {text(limit)}", limit, None, counts[_BINS]))
    return bins


def _scale(limit: float) -> tuple[float, str]:
    if limit >= 1_000_000:
        return 1_000_000, "M"
    if limit >= 1_000:
        return 1_000, "K"
    return 1, ""
