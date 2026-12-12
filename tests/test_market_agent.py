"""Offline integration tests for the market agent."""

import json
import unittest
from unittest.mock import Mock

from app.api.coingecko import CoinGeckoClient
from app.agent.market_agent import run_market_agent
from app.agent.tools import ToolExecutionError, ToolArgumentError
from app.errors import InvalidResponseError


SOL = "So11111111111111111111111111111111111111112"


def tool_call(address=SOL):
    return {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_price_1",
                    "type": "function",
                    "function": {
                        "name": "get_solana_token_price",
                        "arguments": json.dumps({
                            "token_address": address
                        }),
                    },
                }],
            }
        }]
    }


def final_answer(text=None):
    return {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": text if text is not None else json.dumps({"facts": [{"evidence_id": "E1", "path": "/price_usd"}], "interpretations": []}),
            }
        }]
    }


class MarketAgentTests(unittest.TestCase):

    def setUp(self):
        self.ai = Mock()
        self.market = Mock(spec=CoinGeckoClient)

        # Synthetic market data for offline testing only.
        self.market.get_solana_token_price.return_value = {
            "data": {
                "attributes": {
                    "token_prices": {SOL: "50.0"}
                }
            }
        }

    def test_complete_analysis(self):
        self.ai.chat_completion.side_effect = [
            tool_call(),
            final_answer(),
        ]

        result = run_market_agent(
            self.ai,
            self.market,
            "Analyze SOL price",
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["tool_calls_count"], 1)
        self.assertEqual(result["source"], "CoinGecko API")
        self.assertEqual(self.ai.chat_completion.call_count, 2)

        self.market.get_solana_token_price.assert_called_once_with(SOL)

    def test_evidence_recorded(self):
        self.ai.chat_completion.side_effect = [
            tool_call(),
            final_answer(),
        ]

        result = run_market_agent(
            self.ai,
            self.market,
            "Get SOL price",
        )

        evidence = result["evidence"][0]

        self.assertEqual(
            evidence["tool"],
            "get_solana_token_price",
        )

        self.assertEqual(
            evidence["arguments"]["token_address"],
            SOL,
        )

        self.assertEqual(
            evidence["result"]["price_usd"],
            50.0,
        )

    def test_answer_without_tools_rejected(self):
        self.ai.chat_completion.return_value = final_answer(
            "SOL price is 999 USD."
        )

        with self.assertRaises(InvalidResponseError):
            run_market_agent(
                self.ai,
                self.market,
                "Analyze SOL",
            )

        self.market.get_solana_token_price.assert_not_called()

    def test_invalid_address_rejected(self):
        self.ai.chat_completion.return_value = tool_call(
            "invalid-address"
        )

        with self.assertRaises(ToolArgumentError):
            run_market_agent(
                self.ai,
                self.market,
                "Analyze invalid address",
            )

        self.market.get_solana_token_price.assert_not_called()

    def test_empty_prompt_rejected(self):
        with self.assertRaises(ValueError):
            run_market_agent(
                self.ai,
                self.market,
                "   ",
            )

        self.ai.chat_completion.assert_not_called()

    def test_market_failure_not_reported_as_success(self):
        self.ai.chat_completion.return_value = tool_call()

        self.market.get_solana_token_price.side_effect = (
            RuntimeError("Simulated API failure")
        )

        with self.assertRaises(ToolExecutionError):
            run_market_agent(
                self.ai,
                self.market,
                "Analyze SOL",
            )

        self.assertEqual(self.ai.chat_completion.call_count, 1)


if __name__ == "__main__":
    unittest.main()
