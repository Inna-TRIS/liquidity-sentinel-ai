"""Offline tests for market tool integration."""

import unittest
from unittest.mock import Mock

from app.api.coingecko import CoinGeckoClient
from app.agent.market_tools import build_market_registry
from app.agent.tools import ToolExecutionError, ToolArgumentError


SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


class MarketToolsTests(unittest.TestCase):

    def setUp(self):
        self.client = Mock(spec=CoinGeckoClient)
        self.registry = build_market_registry(self.client)

        # Synthetic fixtures for offline tests only.
        self.client.get_solana_token_price.return_value = {
            "data": {
                "attributes": {
                    "token_prices": {
                        SOL: "50.0",
                        USDC: "1.0",
                    },
                    "h24_price_change_percentage": {
                        SOL: "2.5"
                    },
                }
            }
        }

        self.client.get_token_info.return_value = {
            "data": {
                "attributes": {
                    "address": SOL,
                    "name": "Wrapped SOL",
                    "symbol": "SOL",
                }
            }
        }

        self.client.get_trending_pools.return_value = {
            "data": [
                {
                    "attributes": {
                        "name": "Test pool",
                        "address": SOL,
                        "reserve_in_usd": "10000",
                        "volume_usd": {
                            "h24": "50000"
                        },
                    }
                }
            ]
        }

        self.client.get_pool.return_value = {"data": self.client.get_trending_pools.return_value["data"][0]}

    def test_four_tools_registered(self):
        self.assertEqual(
            set(self.registry.names()),
            {
                "get_solana_token_price",
                "get_solana_token_info",
                "get_trending_pools",
                "analyze_pool_liquidity",
            },
        )

    def test_token_price(self):
        result = self.registry.call(
            "get_solana_token_price",
            {"token_address": SOL},
        )
        self.assertEqual(result["address"], SOL)
        self.assertEqual(result["price_usd"], 50.0)
        self.assertEqual(
            result["price_change_percentage_24h"], 2.5
        )
        self.assertEqual(result["source"], "CoinGecko API")
        self.assertTrue(result["retrieved_at_utc"])
        self.client.get_solana_token_price.assert_called_once_with(SOL)

    def test_second_token_price(self):
        result = self.registry.call(
            "get_solana_token_price",
            {"token_address": USDC},
        )
        self.assertEqual(result["address"], USDC)
        self.assertEqual(result["price_usd"], 1.0)
        self.assertIsNone(
            result["price_change_percentage_24h"]
        )

    def test_invalid_address(self):
        with self.assertRaises(ToolArgumentError):
            self.registry.call(
                "get_solana_token_price",
                {"token_address": "invalid-address"},
            )
        self.client.get_solana_token_price.assert_not_called()

    def test_missing_token_price(self):
        self.client.get_solana_token_price.return_value = {
            "data": {
                "attributes": {
                    "token_prices": {USDC: "1.0"}
                }
            }
        }

        with self.assertRaises(ToolExecutionError):
            self.registry.call(
                "get_solana_token_price",
                {"token_address": SOL},
            )

    def test_token_info(self):
        result = self.registry.call(
            "get_solana_token_info",
            {"token_address": SOL},
        )
        self.assertEqual(result["token"]["address"], SOL)
        self.assertEqual(result["token"]["symbol"], "SOL")
        self.assertIsNone(result["token"]["gt_score"])

    def test_token_info_address_mismatch(self):
        with self.assertRaises(ToolExecutionError):
            self.registry.call(
                "get_solana_token_info",
                {"token_address": USDC},
            )

    def test_trending_pools(self):
        result = self.registry.call(
            "get_trending_pools",
            {"limit": 1},
        )

        self.assertEqual(len(result["pools"]), 1)
        self.assertEqual(
            result["pools"][0]["liquidity_usd"], 10000.0
        )

    def test_pool_limit_rejected(self):
        with self.assertRaises(ToolArgumentError):
            self.registry.call(
                "get_trending_pools",
                {"limit": 21},
            )
        self.client.get_trending_pools.assert_not_called()

    def test_pool_limit_wrong_type(self):
        with self.assertRaises(ToolArgumentError):
            self.registry.call(
                "get_trending_pools",
                {"limit": True},
            )
        self.client.get_trending_pools.assert_not_called()

    def test_liquidity_ratio(self):
        result = self.registry.call(
            "analyze_pool_liquidity",
            {"pool_address": SOL},
        )

        self.assertEqual(
            result["volume_to_reserve_24h"], 5.0
        )

    def test_missing_pool(self):
        with self.assertRaises(ToolExecutionError):
            self.registry.call(
                "analyze_pool_liquidity",
                {"pool_address": USDC},
            )

    def test_zero_liquidity(self):
        data = self.client.get_trending_pools.return_value
        data["data"][0]["attributes"]["reserve_in_usd"] = "0"

        result = self.registry.call(
            "analyze_pool_liquidity",
            {"pool_address": SOL},
        )

        self.assertIsNone(result["volume_to_reserve_24h"])

    def test_negative_liquidity_rejected(self):
        data = self.client.get_trending_pools.return_value
        data["data"][0]["attributes"]["reserve_in_usd"] = "-100"

        with self.assertRaises(ToolExecutionError):
            self.registry.call(
                "analyze_pool_liquidity",
                {"pool_address": SOL},
            )


if __name__ == "__main__":
    unittest.main()
