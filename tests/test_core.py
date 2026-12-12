"""Unit tests for normalization, analytics primitives and stress scenarios."""

import unittest

from app.analytics import classify_price_change_24h, pct_change, realized_volatility, simple_returns
from app.data import normalize_market_coin, normalize_onchain_token_price
from app.stress import ShockScenario, apply_shock, stress_values


class NormalizeTest(unittest.TestCase):
    def test_normalize_market_coin(self):
        coin = normalize_market_coin(
            {
                "id": "solana",
                "symbol": "sol",
                "name": "Solana",
                "current_price": "42.5",
                "market_cap": 1000,
                "price_change_percentage_24h": -2.25,
            }
        )
        self.assertEqual(coin.id, "solana")
        self.assertAlmostEqual(coin.current_price, 42.5)
        self.assertAlmostEqual(coin.price_change_percentage_24h, -2.25)

    def test_normalize_market_coin_requires_current_price(self):
        with self.assertRaises(ValueError):
            normalize_market_coin({"id": "solana"})

    def test_normalize_onchain_token_price_picks_matching_address(self):
        raw = {
            "data": [
                {"address": "OtherToken111", "price_usd": 1.0},
                {"address": "So11111111111111111111111111111111111111112", "price_usd": 123.5, "price_change_percentage_24h": 3.5},
            ]
        }
        price = normalize_onchain_token_price(
            raw, network="solana", address="So11111111111111111111111111111111111111112"
        )
        self.assertAlmostEqual(price.price_usd, 123.5)
        self.assertAlmostEqual(price.price_change_percentage_24h, 3.5)


    def test_normalize_onchain_token_price_official_coingecko_structure(self):
        sol = "So11111111111111111111111111111111111111112"
        raw = {
            "data": {
                "id": "request-id",
                "type": "simple_token_price",
                "attributes": {
                    "token_prices": {sol: "173.42", "OtherToken111": "1.25"},
                    "h24_price_change_percentage": {sol: "2.5", "OtherToken111": "9.9"},
                    "market_cap_usd": {sol: "1000"},
                },
            }
        }
        price = normalize_onchain_token_price(raw, network="solana", address=sol)
        self.assertEqual(price.address, sol)
        self.assertAlmostEqual(price.price_usd, 173.42)
        self.assertAlmostEqual(price.price_change_percentage_24h, 2.5)

    def test_normalize_onchain_token_price_mismatched_address_raises(self):
        raw = {"data": [{"address": "OtherToken111", "price_usd": 999.0}]}
        with self.assertRaises(ValueError):
            normalize_onchain_token_price(
                raw, network="solana", address="So11111111111111111111111111111111111111112"
            )

    def test_normalize_onchain_token_price_official_missing_requested_address_raises(self):
        raw = {
            "data": {
                "id": "request-id",
                "type": "simple_token_price",
                "attributes": {"token_prices": {"OtherToken111": "1.25"}},
            }
        }
        with self.assertRaises(ValueError):
            normalize_onchain_token_price(
                raw, network="solana", address="So11111111111111111111111111111111111111112"
            )

    def test_normalize_onchain_token_price_addressless_entry_raises(self):
        raw = {"data": [{"price_usd": 999.0}]}
        with self.assertRaises(ValueError):
            normalize_onchain_token_price(
                raw, network="solana", address="So11111111111111111111111111111111111111112"
            )

    def test_normalize_onchain_token_price_address_match_is_case_sensitive(self):
        sol = "So11111111111111111111111111111111111111112"
        raw = {"data": [{"address": sol.lower(), "price_usd": 1.0}]}
        with self.assertRaises(ValueError):
            normalize_onchain_token_price(raw, network="solana", address=sol)

class AnalyticsTest(unittest.TestCase):
    def test_pct_change(self):
        self.assertAlmostEqual(pct_change(100.0, 110.0), 10.0)
        with self.assertRaises(ValueError):
            pct_change(0.0, 1.0)

    def test_simple_returns_and_volatility(self):
        returns = simple_returns([100.0, 110.0, 99.0])
        self.assertAlmostEqual(returns[0], 0.1)
        self.assertAlmostEqual(returns[1], -0.1)
        self.assertAlmostEqual(realized_volatility([100.0, 110.0, 99.0, 108.9]), 0.0942809, places=5)
        with self.assertRaises(ValueError):
            realized_volatility([100.0, 110.0])

    def test_classify_price_change(self):
        self.assertEqual(classify_price_change_24h(None), "insufficient_data")
        self.assertEqual(classify_price_change_24h(-20.0), "sharp_drop")
        self.assertEqual(classify_price_change_24h(0.5), "normal")


class StressTest(unittest.TestCase):
    def test_apply_shock(self):
        self.assertAlmostEqual(apply_shock(100.0, -30.0), 70.0)
        self.assertAlmostEqual(apply_shock(100.0, -100.0), 0.0)
        with self.assertRaises(ValueError):
            apply_shock(100.0, -101.0)

    def test_stress_values(self):
        results = stress_values(
            100.0,
            1000.0,
            [ShockScenario(name="severe", price_change_pct=-30.0, liquidity_change_pct=-50.0)],
        )
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0].stressed_price, 70.0)
        self.assertAlmostEqual(results[0].stressed_liquidity, 500.0)


if __name__ == "__main__":
    unittest.main()

