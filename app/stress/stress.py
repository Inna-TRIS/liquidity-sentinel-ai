"""Deterministic, side-effect-free stress testing primitives."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ShockScenario:
    name: str
    price_change_pct: float
    liquidity_change_pct: float = 0.0


@dataclass(frozen=True)
class StressResult:
    scenario: str
    stressed_price: float
    stressed_liquidity: float


def apply_shock(value: float, change_pct: float) -> float:
    """Apply a percentage shock. change_pct below -100 is rejected."""
    if isinstance(value, bool) or isinstance(change_pct, bool):
        raise ValueError("Shock parameters must not be boolean")
    base = float(value)
    pct = float(change_pct)
    if not (math.isfinite(base) and math.isfinite(pct)):
        raise ValueError("value and change_pct must be finite numbers")
    if pct < -100.0:
        raise ValueError("change_pct below -100 would invert the sign of the value")
    if base < 0:
        raise ValueError("value must not be negative")
    result = base * (1.0 + pct / 100.0)
    if not math.isfinite(result):
        raise ValueError("Shock result must be finite")
    return result


def stress_values(price: float, liquidity: float, scenarios: list[ShockScenario]) -> list[StressResult]:
    """Apply each scenario to a price and a liquidity value."""
    results: list[StressResult] = []
    for scenario in scenarios:
        results.append(
            StressResult(
                scenario=scenario.name,
                stressed_price=apply_shock(price, scenario.price_change_pct),
                stressed_liquidity=apply_shock(liquidity, scenario.liquidity_change_pct),
            )
        )
    return results


# Illustrative default scenarios only; callers supply their own in reports.
DEFAULT_SCENARIOS: list[ShockScenario] = [
    ShockScenario(name="mild_drawdown", price_change_pct=-10.0, liquidity_change_pct=-20.0),
    ShockScenario(name="severe_drawdown", price_change_pct=-30.0, liquidity_change_pct=-50.0),
    ShockScenario(name="extreme_drawdown", price_change_pct=-60.0, liquidity_change_pct=-80.0),
]
