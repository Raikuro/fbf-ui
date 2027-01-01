"""Unit tests of the histogram and the percentiles of terminal wealth."""

from __future__ import annotations

import pytest

from fbf.ui.wealth_distribution import wealth_histogram, wealth_percentiles


def test_bins_and_labels() -> None:
    bins = wealth_histogram((9_800_000.0,))

    assert len(bins) == 21
    assert bins[0].label == "0–0.49M"
    assert bins[-1].label == "≥ 9.8M"
    assert bins[-1].upper is None
    assert bins[-1].lower == pytest.approx(9_800_000.0)
    assert [item.count for item in bins] == [0] * 20 + [1]
    assert sum(item.share for item in bins) == pytest.approx(1.0)


def test_the_open_bin_starts_at_its_limit() -> None:
    wealth = (0.0, 0.0, 0.0, 100.0, 1_000.0)
    bins = wealth_histogram(wealth)
    assert len(bins) == 21
    assert sum(item.count for item in bins) == len(wealth)
    assert bins[-1].count == 1
    assert sum(item.share for item in bins) == pytest.approx(1.0)

    boundary = wealth_histogram((0.0, 100.0, 100.0, 100.0, 100.0))
    assert boundary[-1].label == "≥ 100"
    assert boundary[-1].count == 4


def test_equal_wealth_gives_different_labels() -> None:
    bins = wealth_histogram((1_000.0, 1_000.0, 1_000.0))
    assert sum(item.count for item in bins) == 3
    assert sum(item.share for item in bins) == pytest.approx(1.0)
    assert len({item.label for item in bins}) == len(bins)


def test_zero_wealth_and_no_cohorts() -> None:
    assert [(item.label, item.count) for item in wealth_histogram((0.0,) * 4)] == [("0", 4)]
    mixed = wealth_histogram((0.0,) * 99 + (50.0,))
    assert [(item.label, item.count) for item in mixed] == [("0", 99), ("> 0", 1)]
    assert wealth_histogram(()) == []


def test_percentiles_are_interpolated() -> None:
    result = wealth_percentiles((40.0, 10.0, 20.0, 30.0, 0.0))
    assert (result.p10, result.p50, result.p90) == pytest.approx((4.0, 20.0, 36.0))
    single = wealth_percentiles((42.0,))
    assert single.p10 == single.p50 == single.p90 == 42.0
    empty = wealth_percentiles(())
    assert empty.p10 == empty.p50 == empty.p90 == 0.0
