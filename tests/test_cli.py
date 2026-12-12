"""Offline tests that CLI output never contains configured secret values."""

import contextlib
import io
import unittest
from unittest import mock

from app.config import Settings
from app.errors import ApiError
from app.ui.cli import cmd_check_env, cmd_ping_coingecko

FAKE_OPENROUTER = "fake-openrouter-cli-secret"
FAKE_COINGECKO = "fake-coingecko-cli-secret"


class CliRedactionTest(unittest.TestCase):
    def test_check_env_prints_presence_without_secret_values(self):
        settings = Settings(
            openrouter_api_key=FAKE_OPENROUTER,
            coingecko_api_key=FAKE_COINGECKO,
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_check_env(settings), 0)
        output = out.getvalue()
        self.assertIn("OPENROUTER_API_KEY_present=True", output)
        self.assertIn("COINGECKO_API_KEY_present=True", output)
        self.assertNotIn(FAKE_OPENROUTER, output)
        self.assertNotIn(FAKE_COINGECKO, output)

    def test_ping_error_message_is_redacted_before_print(self):
        settings = Settings(coingecko_api_key=FAKE_COINGECKO)
        failure = ApiError(
            f"upstream failed api_key={FAKE_COINGECKO} Bearer bearertokenvalue",
            status_code=502,
            endpoint="ping",
        )
        err = io.StringIO()
        with mock.patch("app.ui.cli._coingecko_client", side_effect=failure):
            with contextlib.redirect_stderr(err):
                result = cmd_ping_coingecko(settings)
        output = err.getvalue()
        self.assertEqual(result, 1)
        self.assertNotIn(FAKE_COINGECKO, output)
        self.assertNotIn("bearertokenvalue", output)
        self.assertIn("***REDACTED***", output)

    def test_missing_coingecko_key_message_contains_no_secret_values(self):
        settings = Settings(openrouter_api_key=FAKE_OPENROUTER)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = cmd_ping_coingecko(settings)
        output = err.getvalue()
        self.assertEqual(result, 2)
        self.assertIn("COINGECKO_API_KEY is not set", output)
        self.assertNotIn(FAKE_OPENROUTER, output)


if __name__ == "__main__":
    unittest.main()
