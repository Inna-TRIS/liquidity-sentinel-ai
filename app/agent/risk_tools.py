"""Deterministic risk research tools."""

from __future__ import annotations

from ..analytics.core import classify_price_change_24h
from ..stress.stress import apply_shock, DEFAULT_SCENARIOS
from .market_tools import build_market_registry, _address
from .tools import ToolSpec


def build_risk_registry(client):
    registry = build_market_registry(client)

    def analyze_token_price(args):
        result = registry.call(
            "get_solana_token_price",
            {"token_address": args["token_address"]},
        )

        change = result["price_change_percentage_24h"]

        return {
            **result,
            "price_change_label": classify_price_change_24h(change),
            "method": "rule-based 24h price change classification",
            "limitation": (
                "A single 24h change does not measure "
                "historical volatility or predict future prices."
            ),
        }

    def stress_test_pool(args):
        drop = args.get("liquidity_drop_pct")

        if drop is not None:
            if not 0 <= drop <= 100:
                raise ValueError(
                    "Liquidity drop must be between 0 and 100"
                )

        pool = registry.call(
            "analyze_pool_liquidity",
            {"pool_address": args["pool_address"]},
        )

        base = pool["liquidity_usd"]

        if base is None:
            raise ValueError("Pool liquidity data unavailable")

        if drop is None:
            scenarios = [
                (s.name, s.liquidity_change_pct)
                for s in DEFAULT_SCENARIOS
            ]
        else:
            scenarios = [
                ("custom_drawdown", -float(drop))
            ]

        results = []

        for name, change in scenarios:
            remaining = apply_shock(base, change)

            results.append({
                "scenario": name,
                "liquidity_change_pct": change,
                "stressed_liquidity_usd": remaining,
                "reserve_reduction_usd": base - remaining,
            })

        return {
            "network": pool["network"],
            "pool_address": pool["address"],
            "pool_name": pool["name"],
            "base_liquidity_usd": base,
            "source": pool["source"],
            "retrieved_at_utc": pool["retrieved_at_utc"],
            "scope": pool["scope"],
            "scenarios": results,
            "method": "deterministic percentage shock",
            "is_forecast": False,
            "limitation": (
                "Illustrative reserve reduction only. "
                "Not a forecast, investor loss calculation, "
                "or AMM price impact simulation."
            ),
        }

    registry.register(ToolSpec(
        name="analyze_token_price",
        handler=analyze_token_price,
        validator=lambda args: _address(args["token_address"]),
        description=(
            "Classify a real Solana token's 24h price change."
        ),
        parameters={
            "type": "object",
            "properties": {
                "token_address": {"type": "string"},
            },
            "required": ["token_address"],
            "additionalProperties": False,
        },
    ))

    registry.register(ToolSpec(
        name="stress_test_pool",
        handler=stress_test_pool,
        validator=lambda args: _address(args["pool_address"]),
        description=(
            "Simulate reserve reduction for an exact-address "
            "Solana liquidity pool. Use default scenarios or "
            "a custom liquidity drop between 0 and 100 percent."
        ),
        parameters={
            "type": "object",
            "properties": {
                "pool_address": {"type": "string"},
                "liquidity_drop_pct": {
                    "type": "number",
                    "description": "Optional reduction from 0 to 100 percent",
                    "minimum": 0,
                    "maximum": 100,
                },
            },
            "required": ["pool_address"],
            "additionalProperties": False,
        },
    ))

    return registry
