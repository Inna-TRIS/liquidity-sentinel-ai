"""Offline tests for deterministic risk tools."""

import unittest
from unittest.mock import Mock

from app.api.coingecko import CoinGeckoClient
from app.agent.risk_tools import build_risk_registry
from app.agent.tools import ToolExecutionError, ToolArgumentError


SOL = "So11111111111111111111111111111111111111112"


class RiskToolsTests(unittest.TestCase):

    def setUp(self):
        self.client = Mock(spec=CoinGeckoClient)
        self.registry = build_risk_registry(self.client)

        self.client.get_solana_token_price.return_value = {
            "data": {
                "attributes": {
                    "token_prices": {SOL: "50.0"},
                    "h24_price_change_percentage": {
                        SOL: "-20.0"
                    },
                }
            }
        }

        self.client.get_trending_pools.return_value = {
            "data": [{
                "attributes": {
                    "name": "Test pool",
                    "address": SOL,
                    "reserve_in_usd": "10000",
                    "volume_usd": {"h24": "50000"},
                }
            }]
        }

        self.client.get_pool.return_value = {"data": self.client.get_trending_pools.return_value["data"][0]}

    def test_six_tools_registered(self):
        self.assertEqual(len(self.registry.names()), 6)

    def test_sharp_price_drop(self):
        result = self.registry.call(
            "analyze_token_price",
            {"token_address": SOL},
        )

        self.assertEqual(
            result["price_change_label"],
            "sharp_drop",
        )
        self.assertEqual(result["price_usd"], 50.0)

    def test_missing_price_change(self):
        attributes = self.client.get_solana_token_price.return_value
        attributes["data"]["attributes"].pop(
            "h24_price_change_percentage"
        )

        result = self.registry.call(
            "analyze_token_price",
            {"token_address": SOL},
        )

        self.assertEqual(
            result["price_change_label"],
            "insufficient_data",
        )

    def test_default_stress_scenarios(self):
        result = self.registry.call(
            "stress_test_pool",
            {"pool_address": SOL},
        )

        scenarios = result["scenarios"]

        self.assertEqual(len(scenarios), 3)

        for scenario, expected in zip(
            scenarios, [8000, 5000, 2000]
        ):
            self.assertAlmostEqual(
                scenario["stressed_liquidity_usd"],
                expected,
            )

        self.assertFalse(result["is_forecast"])

    def test_custom_stress_scenario(self):
        result = self.registry.call(
            "stress_test_pool",
            {
                "pool_address": SOL,
                "liquidity_drop_pct": 35,
            },
        )

        scenario = result["scenarios"][0]

        self.assertAlmostEqual(
            scenario["stressed_liquidity_usd"],
            6500,
        )

        self.assertAlmostEqual(
            scenario["reserve_reduction_usd"],
            3500,
        )

    def test_full_liquidity_reduction(self):
        result = self.registry.call(
            "stress_test_pool",
            {
                "pool_address": SOL,
                "liquidity_drop_pct": 100,
            },
        )

        self.assertEqual(
            result["scenarios"][0]["stressed_liquidity_usd"],
            0,
        )

    def test_invalid_shock_range(self):
        for value in (-1, 101):
            with self.subTest(value=value):
                with self.assertRaises(ToolArgumentError):
                    self.registry.call(
                        "stress_test_pool",
                        {
                            "pool_address": SOL,
                            "liquidity_drop_pct": value,
                        },
                    )

        self.client.get_trending_pools.assert_not_called()

    def test_invalid_shock_type(self):
        for value in (True, "50", float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(ToolArgumentError):
                    self.registry.call(
                        "stress_test_pool",
                        {
                            "pool_address": SOL,
                            "liquidity_drop_pct": value,
                        },
                    )

        self.client.get_trending_pools.assert_not_called()

    def test_missing_liquidity(self):
        data = self.client.get_trending_pools.return_value
        data["data"][0]["attributes"].pop("reserve_in_usd")

        with self.assertRaises(ToolExecutionError):
            self.registry.call(
                "stress_test_pool",
                {"pool_address": SOL},
            )


if __name__ == "__main__":
    unittest.main()
