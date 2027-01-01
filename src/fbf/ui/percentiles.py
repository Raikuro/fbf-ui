"""Linear-interpolated percentiles shared by the statistics and the wealth distribution."""

from __future__ import annotations

import math
from collections.abc import Sequence


def linear_percentile(ordered: Sequence[float], fraction: float) -> float:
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
