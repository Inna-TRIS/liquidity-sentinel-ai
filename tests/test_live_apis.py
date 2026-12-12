"""Live API integration checks (separate from offline unit tests).

Run explicitly from the project root:

    $env:RUN_LIVE_API_TESTS = "1"
    python -m unittest tests.test_live_apis -v

Without RUN_LIVE_API_TESTS=1 every test is skipped. A missing API key is
also a skip with an explanatory message, never a fabricated pass. These
tests call the real CoinGecko Pro and OpenRouter APIs.
"""

import os
import unittest

from app.agent import ToolCallingAgent, ToolRegistry, make_echo_check_tool
from app.api import CoinGeckoClient, OpenRouterClient, extract_text_content
from app.config import Settings

RUN_LIVE = os.environ.get("RUN_LIVE_API_TESTS") == "1"


@unittest.skipUnless(RUN_LIVE, "Set RUN_LIVE_API_TESTS=1 to run real API checks")
class CoinGeckoLiveTest(unittest.TestCase):
    def setUp(self):
        self.settings = Settings.from_env()
        if not self.settings.coingecko_api_key:
            self.skipTest("COINGECKO_API_KEY is not set; live CoinGecko check skipped honestly")

    def test_ping(self):
        client = CoinGeckoClient(
            self.settings.require_coingecko_api_key(),
            base_url=self.settings.coingecko_base_url,
            timeout=self.settings.request_timeout_seconds,
        )
        message = client.ping()
        self.assertIsInstance(message, str)
        self.assertTrue(message.strip())


@unittest.skipUnless(RUN_LIVE, "Set RUN_LIVE_API_TESTS=1 to run real API checks")
class OpenRouterLiveTest(unittest.TestCase):
    def setUp(self):
        self.settings = Settings.from_env()
        if not self.settings.openrouter_api_key:
            self.skipTest("OPENROUTER_API_KEY is not set; live OpenRouter check skipped honestly")
        self.client = OpenRouterClient(
            self.settings.require_openrouter_api_key(),
            base_url=self.settings.openrouter_base_url,
            timeout=max(self.settings.request_timeout_seconds, 30.0),
            http_referer=self.settings.openrouter_http_referer,
            title=self.settings.openrouter_title,
        )

    def test_list_models(self):
        models = self.client.list_models()
        self.assertGreater(len(models), 0)

    def test_free_chat_completion(self):
        response = self.client.chat_completion(
            messages=[{"role": "user", "content": "Reply with exactly: LIQUIDITY_SENTINEL_OK"}],
            model=self.settings.openrouter_model,
            temperature=0.0,
            max_tokens=512,
        )
        message = response["choices"][0]["message"]
        text = extract_text_content(message.get("content"))
        self.assertIsInstance(text, str)
        self.assertEqual(text, "LIQUIDITY_SENTINEL_OK")

    def test_free_tool_calling_with_local_echo_tool(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        agent = ToolCallingAgent(self.client, registry, model=self.settings.openrouter_model)
        final = agent.run(
            "Call the echo_check tool exactly once with message 'ping', then confirm what it echoed."
        )
        self.assertEqual(recorded, ["ping"])
        self.assertTrue(final.strip())


if __name__ == "__main__":
    unittest.main()

