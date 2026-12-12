"""Unit tests for API clients using a fake transport.

These tests verify request construction and error mapping only. They do
not contact any real API and must never be reported as live checks.
"""

import json
import unittest

from app.api import CoinGeckoClient, OpenRouterClient, extract_text_content
from app.errors import AuthenticationError, ApiError, ApiTimeoutError, InvalidResponseError, RateLimitError


def _json_bytes(payload):
    return json.dumps(payload).encode("utf-8")


class FakeTransport:
    def __init__(self, queue):
        self._queue = list(queue)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body, "timeout": timeout})
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class CoinGeckoClientTest(unittest.TestCase):
    def _client(self, transport):
        return CoinGeckoClient("TEST-KEY-NOT-REAL", transport=transport, max_retries=1, retry_delay_seconds=0.0)

    def test_ping_sends_header_key_and_no_query_key(self):
        transport = FakeTransport([(200, _json_bytes({"gecko_says": "(V3) To the Moon!"}))])
        self.assertEqual(self._client(transport).ping(), "(V3) To the Moon!")
        call = transport.calls[0]
        self.assertEqual(call["headers"]["x-cg-pro-api-key"], "TEST-KEY-NOT-REAL")
        self.assertTrue(call["url"].endswith("/ping"))
        self.assertNotIn("TEST-KEY-NOT-REAL", call["url"])

    def test_onchain_token_price_path_and_params(self):
        transport = FakeTransport([(200, _json_bytes({"data": {"address": "Addr1", "price_usd": 1.5}}))])
        result = self._client(transport).get_solana_token_price("Addr1")
        self.assertEqual(result["data"]["price_usd"], 1.5)
        url = transport.calls[0]["url"]
        self.assertIn("/onchain/simple/networks/solana/token_price/Addr1", url)
        self.assertIn("include_24hr_price_change=true", url)

    def test_authentication_error_not_retried(self):
        transport = FakeTransport([(401, _json_bytes({"error": "unauthorized"}))])
        with self.assertRaises(AuthenticationError):
            self._client(transport).ping()
        self.assertEqual(len(transport.calls), 1)

    def test_rate_limit_is_retried_once_then_succeeds(self):
        transport = FakeTransport([
            (429, _json_bytes({"error": "slow down"})),
            (200, _json_bytes({"gecko_says": "ok"})),
        ])
        self.assertEqual(self._client(transport).ping(), "ok")
        self.assertEqual(len(transport.calls), 2)

    def test_rate_limit_exhausting_retries_raises(self):
        transport = FakeTransport([(429, b"{}"), (429, b"{}")])
        with self.assertRaises(RateLimitError):
            self._client(transport).ping()
        self.assertEqual(len(transport.calls), 2)

    def test_server_error_raises_api_error(self):
        transport = FakeTransport([(500, b"{}"), (500, b"{}")])
        with self.assertRaises(ApiError) as ctx:
            self._client(transport).ping()
        self.assertEqual(ctx.exception.status_code, 500)

    def test_invalid_json_raises_invalid_response(self):
        transport = FakeTransport([(200, b"not-json")])
        with self.assertRaises(InvalidResponseError):
            self._client(transport).ping()

    def test_timeout_raises_timeout_error(self):
        transport = FakeTransport([TimeoutError("slow"), TimeoutError("slow")])
        with self.assertRaises(ApiTimeoutError):
            self._client(transport).ping()
        self.assertEqual(len(transport.calls), 2)


class OpenRouterClientTest(unittest.TestCase):
    def test_chat_completion_defaults_to_free_router_and_passes_tools(self):
        transport = FakeTransport([
            (200, _json_bytes({"model": "some/free-model", "choices": [{"message": {"role": "assistant", "content": "hi"}}]}))
        ])
        client = OpenRouterClient("TEST-KEY-NOT-REAL", transport=transport, retry_delay_seconds=0.0)
        tools = [{"type": "function", "function": {"name": "echo_check", "parameters": {"type": "object"}}}]
        result = client.chat_completion(messages=[{"role": "user", "content": "ping"}], tools=tools, tool_choice="auto")
        self.assertEqual(result["model"], "some/free-model")
        payload = json.loads(transport.calls[0]["body"].decode("utf-8"))
        self.assertEqual(payload["model"], "openrouter/free")
        self.assertEqual(payload["tools"], tools)
        self.assertEqual(transport.calls[0]["headers"]["Authorization"], "Bearer TEST-KEY-NOT-REAL")

    def test_extract_text_content_supports_parts_and_none(self):
        self.assertEqual(extract_text_content("hello"), "hello")
        parts = [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]
        self.assertEqual(extract_text_content(parts), "ab")
        self.assertIsNone(extract_text_content(None))
        self.assertIsNone(extract_text_content([]))
        self.assertEqual(extract_text_content(""), "")
    def test_list_models_and_supports_tools(self):
        transport = FakeTransport([
            (200, _json_bytes({"data": [{"id": "example/free", "supported_parameters": ["tools"]}]}))
        ])
        client = OpenRouterClient("TEST-KEY-NOT-REAL", transport=transport, retry_delay_seconds=0.0)
        self.assertTrue(client.model_supports_tools("example/free"))


if __name__ == "__main__":
    unittest.main()

