"""Regression tests for reasoning exhausting the output budget; all responses are synthetic."""
import json
import unittest
from unittest.mock import Mock, patch

from app.agent.market_agent import run_market_agent
from app.api.coingecko import CoinGeckoClient
from app.api.openrouter import OpenRouterClient
from app.errors import ApiError, InvalidResponseError
from tests.test_api_clients import FakeTransport, _json_bytes
from tests.test_market_agent import SOL, tool_call, final_answer


class ReasoningBudgetTests(unittest.TestCase):
    def client(self, responses):
        transport = FakeTransport([(200, _json_bytes(item)) for item in responses])
        return OpenRouterClient("TEST-KEY-NOT-REAL", transport=transport), transport

    def market(self):
        client = Mock(spec=CoinGeckoClient)
        client.get_solana_token_price.return_value = {
            "data": {"attributes": {"token_prices": {SOL: "50.0"}}}
        }
        return client

    def test_low_effort_with_same_token_cap_and_free_router(self):
        client, transport = self.client([final_answer("ok")])
        client.chat_completion([{"role": "user", "content": "Synthetic check"}])
        self.assertEqual(len(transport.calls), 1)
        payload = json.loads(transport.calls[0]["body"])
        self.assertEqual(payload["model"], "openrouter/free")
        self.assertEqual(payload["max_tokens"], 2048)
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertNotIn("models", payload)

    def test_explicit_smaller_token_cap_not_raised(self):
        client, transport = self.client([final_answer("ok")])
        client.chat_completion([], max_tokens=512)
        payload = json.loads(transport.calls[0]["body"])
        self.assertEqual(payload["max_tokens"], 512)
        self.assertEqual(payload["reasoning"], {"effort": "low"})

    def test_nonreasoning_response_needs_no_extra_discovery(self):
        response = final_answer("Synthetic nonreasoning output")
        client, transport = self.client([response])
        self.assertEqual(client.chat_completion([]), response)
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(transport.calls[0]["url"].endswith("/chat/completions"))

    def test_policy_sent_in_both_tool_rounds_without_stripping_reasoning_details(self):
        first, final = tool_call(), final_answer()
        details = [{"type": "reasoning.text", "text": "Synthetic test reasoning", "index": 0}]
        first["choices"][0]["message"]["reasoning_details"] = details
        first["choices"][0]["finish_reason"] = "tool_calls"
        final["choices"][0]["finish_reason"] = "stop"
        client, transport = self.client([first, final])
        result = run_market_agent(client, self.market(), "Synthetic SOL check")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["facts"][0]["value"], 50.0)
        self.assertEqual(len(transport.calls), 2)
        for call in transport.calls:
            payload = json.loads(call["body"])
            self.assertEqual(payload["reasoning"], {"effort": "low"})
            self.assertEqual(payload["max_tokens"], 2048)
            self.assertEqual(payload["model"], "openrouter/free")
        messages = json.loads(transport.calls[1]["body"])["messages"]
        assistant = next(item for item in messages if item["role"] == "assistant")
        self.assertEqual(assistant["reasoning_details"], details)

    def test_reported_reasoning_exhaustion_keeps_evidence_and_no_retry(self):
        first = tool_call()
        first["choices"][0]["finish_reason"] = "tool_calls"
        exhausted = {
            "model": "liquid/lfm-3-1.7b:free",
            "usage": {"completion_tokens": 2048,
                      "completion_tokens_details": {"reasoning_tokens": 2048}},
            "choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": None}}],
        }
        client, transport = self.client([first, exhausted])
        market = self.market()
        with patch("app.agent.market_agent.verify_answer") as verify:
            with self.assertRaises(InvalidResponseError) as caught:
                run_market_agent(client, market, "Synthetic SOL check")
            verify.assert_not_called()
        self.assertIn("generation limit reached", str(caught.exception))
        self.assertIn("No automatic retry", str(caught.exception))
        self.assertEqual(len(transport.calls), 2)
        market.get_solana_token_price.assert_called_once_with(SOL)
        self.assertEqual(len(caught.exception.evidence), 1)
        last = caught.exception.agent_trace[-1]
        self.assertEqual(last["model"], exhausted["model"])
        self.assertEqual(last["usage"], exhausted["usage"])
        self.assertEqual(last["finish_reason"], "length")

    def test_nonempty_truncated_json_is_rejected(self):
        response = final_answer()
        response["choices"][0]["finish_reason"] = "length"
        client, transport = self.client([tool_call(), response])
        with self.assertRaises(InvalidResponseError) as caught:
            run_market_agent(client, self.market(), "Synthetic SOL check")
        self.assertIn("generation limit reached", str(caught.exception))
        self.assertEqual(len(transport.calls), 2)

    def test_provider_rejection_is_not_retried_without_policy(self):
        transport = FakeTransport([(400, b'{"error":"Unsupported reasoning parameter"}')])
        client = OpenRouterClient("TEST-KEY-NOT-REAL", transport=transport)
        with self.assertRaises(ApiError):
            client.chat_completion([])
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(json.loads(transport.calls[0]["body"])["reasoning"], {"effort": "low"})

    def test_other_abnormal_finish_reason_remains_rejected(self):
        response = final_answer("Filtered synthetic output")
        response["choices"][0]["finish_reason"] = "content_filter"
        client, transport = self.client([tool_call(), response])
        with self.assertRaises(InvalidResponseError):
            run_market_agent(client, self.market(), "Synthetic SOL check")
        self.assertEqual(len(transport.calls), 2)
