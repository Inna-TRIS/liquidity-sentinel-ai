"""Small pure analytical primitives. No I/O, no trading decisions."""

from __future__ import annotations

import math
import statistics
from typing import Sequence


def _validated(prices: Sequence[float]) -> list[float]:
    if any(isinstance(price, bool) for price in prices):
        raise ValueError("prices must not be boolean")
    values = [float(price) for price in prices]
    for value in values:
        if not math.isfinite(value):
            raise ValueError("prices must be finite numbers")
    return values


def pct_change(old: float, new: float) -> float:
    """Percentage change from old to new. old must be non-zero."""
    if isinstance(old, bool) or isinstance(new, bool):
        raise ValueError("prices must not be boolean")
    old_value = float(old)
    new_value = float(new)
    if not (math.isfinite(old_value) and math.isfinite(new_value)):
        raise ValueError("prices must be finite numbers")
    if old_value == 0:
        raise ValueError("old price must not be zero")
    return (new_value - old_value) / old_value * 100.0


def simple_returns(prices: Sequence[float]) -> list[float]:
    """Per-step simple returns (fractions, not percents)."""
    values = _validated(prices)
    returns: list[float] = []
    for previous, current in zip(values, values[1:]):
        if previous == 0:
            raise ValueError("prices must not contain zero before a return step")
        returns.append(current / previous - 1.0)
    return returns


def realized_volatility(prices: Sequence[float]) -> float:
    """Population standard deviation of simple returns.

    Requires at least two prices (one return gives zero by definition
    only when there are at least two returns; fewer data is an error so
    callers do not silently treat missing data as calm markets).
    """
    returns = simple_returns(prices)
    if len(returns) < 2:
        raise ValueError("at least three prices are required for volatility")
    return float(statistics.pstdev(returns))


def classify_price_change_24h(change_pct: float | None) -> str:
    """Coarse descriptive label for a 24h price change (not advice)."""
    if change_pct is None:
        return "insufficient_data"
    if isinstance(change_pct, bool):
        raise ValueError("price change must not be boolean")
    value = float(change_pct)
    if not math.isfinite(value):
        return "insufficient_data"
    if value <= -15.0:
        return "sharp_drop"
    if value <= -7.0:
        return "significant_drop"
    if value >= 15.0:
        return "sharp_rise"
    return "normal"
