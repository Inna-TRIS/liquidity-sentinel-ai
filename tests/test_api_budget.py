import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app.api.budget import reserve_attempt
from app.api.openrouter import OpenRouterClient
from app.api._http import NoRedirect, _open_request
from app.api._http import request_json, default_transport
from app.errors import ConfigurationError, RateLimitError, ApiTimeoutError


CG = "https://pro-api.coingecko.com/api/v3/ping"
OR = "https://openrouter.ai/api/v1/chat/completions"


class ApiBudgetTests(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        settings = {
            "LIQUIDITY_API_BUDGET_DB": str(
                Path(folder.name) / "budget.sqlite3"
            ),
            "LIQUIDITY_CG_PER_MINUTE": "2",
            "LIQUIDITY_CG_PER_DAY": "3",
            "LIQUIDITY_OR_PER_MINUTE": "1",
            "LIQUIDITY_OR_PER_DAY": "2",
        }

        patcher = patch.dict(os.environ, settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_minute_limit(self):
        reserve_attempt(CG, now=120)
        reserve_attempt(CG, now=120)

        with self.assertRaises(RateLimitError):
            reserve_attempt(CG, now=120)

        reserve_attempt(CG, now=180)

    def test_daily_limit(self):
        for timestamp in (120, 180, 240):
            reserve_attempt(CG, now=timestamp)

        with self.assertRaises(RateLimitError):
            reserve_attempt(CG, now=300)

        reserve_attempt(CG, now=86400)

    def test_independent_providers(self):
        reserve_attempt(OR, now=120)

        with self.assertRaises(RateLimitError):
            reserve_attempt(OR, now=120)

        reserve_attempt(CG, now=120)

    def test_unknown_origin(self):
        with self.assertRaises(ConfigurationError):
            reserve_attempt("https://invalid.example/api")

    def test_post_timeout_is_not_retried(self):
        with patch(
            "app.api.budget.time.time",
            return_value=120,
        ):
            with patch(
                "app.api._http._open_request",
                side_effect=TimeoutError,
            ) as network:

                with self.assertRaises(ApiTimeoutError):
                    request_json(
                        default_transport,
                        "POST",
                        OR,
                        {},
                        max_retries=1,
                        retry_delay_seconds=0,
                    )

                self.assertEqual(network.call_count, 1)


    def test_paid_model_blocked(self):
        client = OpenRouterClient("test-key")

        with patch.object(client, "_request") as request:
            with self.assertRaises(ConfigurationError):
                client.chat_completion(
                    [{"role": "user", "content": "Test"}],
                    model="paid-model",
                )

            request.assert_not_called()

    def test_free_model_token_limit(self):
        client = OpenRouterClient("test-key")

        with patch.object(
            client,
            "_request",
            return_value={"choices": [{"message": {}}]},
        ) as request:

            client.chat_completion(
                [{"role": "user", "content": "Test"}]
            )

            payload = request.call_args.args[2]

            self.assertEqual(payload["model"], "openrouter/free")
            self.assertEqual(payload["max_tokens"], 2048)

            with self.assertRaises(ConfigurationError):
                client.chat_completion([], max_tokens=3000)

            self.assertEqual(request.call_count, 1)

    def test_redirects_disabled(self):
        handler = NoRedirect()

        self.assertIsNone(
            handler.redirect_request(
                None, None, 302, "", {},
                "https://invalid.example",
            )
        )

        with patch(
            "app.api._http.urllib.request.build_opener"
        ) as builder:

            _open_request(None, 1)

            handlers = builder.call_args.args

            self.assertTrue(
                any(isinstance(x, NoRedirect) for x in handlers)
            )

            builder.return_value.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
