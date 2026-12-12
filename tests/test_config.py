"""Unit tests for configuration loading and secret-redacting logging."""

import io
import math
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

from app.config import Settings, load_env_file
from app.errors import ConfigurationError
from app.logging_setup import SecretRedactionFilter, configure_logging

TESTS_DIR = Path(__file__).resolve().parent


class SettingsTest(unittest.TestCase):
    def test_from_env_reads_keys_without_exposing_them_in_repr(self):
        settings = Settings.from_env(
            environ={
                "OPENROUTER_API_KEY": "test-openrouter-value",
                "COINGECKO_API_KEY": "test-coingecko-value",
            },
            env_file=None,
        )
        self.assertEqual(settings.openrouter_model, "openrouter/free")
        representation = repr(settings)
        self.assertNotIn("test-openrouter-value", representation)
        self.assertNotIn("test-coingecko-value", representation)
        self.assertIn("set", representation)

    def test_missing_keys_raise_named_configuration_errors(self):
        settings = Settings.from_env(environ={}, env_file=None)
        self.assertIsNone(settings.openrouter_api_key)
        self.assertIsNone(settings.coingecko_api_key)
        with self.assertRaises(ConfigurationError) as ctx:
            settings.require_openrouter_api_key()
        self.assertIn("OPENROUTER_API_KEY", str(ctx.exception))
        with self.assertRaises(ConfigurationError) as ctx:
            settings.require_coingecko_api_key()
        self.assertIn("COINGECKO_API_KEY", str(ctx.exception))

    def test_from_env_accepts_positive_finite_timeout(self):
        settings = Settings.from_env(
            environ={"REQUEST_TIMEOUT_SECONDS": "2.5"}, env_file=None
        )
        self.assertEqual(settings.request_timeout_seconds, 2.5)
        self.assertTrue(math.isfinite(settings.request_timeout_seconds))
        self.assertGreater(settings.request_timeout_seconds, 0)
    def test_invalid_timeout_is_configuration_error(self):
        with self.assertRaises(ConfigurationError):
            Settings.from_env(environ={"REQUEST_TIMEOUT_SECONDS": "not-a-number"}, env_file=None)

    def test_from_env_rejects_non_finite_and_non_positive_timeouts(self):
        for value in ("nan", "inf", "-inf", "0", "-1"):
            with self.subTest(value=value):
                with self.assertRaises(ConfigurationError):
                    Settings.from_env(
                        environ={"REQUEST_TIMEOUT_SECONDS": value}, env_file=None
                    )

    def test_direct_settings_rejects_invalid_timeout_values(self):
        for value in (float("nan"), float("inf"), float("-inf"), 0.0, -1.5):
            with self.subTest(value=value):
                with self.assertRaises(ConfigurationError):
                    Settings(request_timeout_seconds=value)

    def test_str_and_repr_do_not_expose_api_keys(self):
        settings = Settings(
            openrouter_api_key="fake-openrouter-secret",
            coingecko_api_key="fake-coingecko-secret",
        )
        for rendered in (repr(settings), str(settings)):
            self.assertNotIn("fake-openrouter-secret", rendered)
            self.assertNotIn("fake-coingecko-secret", rendered)
    def test_env_file_loads_without_overriding_existing_values(self):
        key = "LIQUIDITY_SENTINEL_TEST_KEY"
        os.environ[key] = "original-value"
        try:
            with tempfile.TemporaryDirectory(dir=TESTS_DIR) as tmp:
                env_path = Path(tmp) / ".env"
                env_path.write_text(f"{key}=replacement-value\nOTHER_TEST_KEY=loaded-value\n", encoding="utf-8")
                self.assertTrue(load_env_file(env_path))
                self.assertEqual(os.environ[key], "original-value")
                self.assertEqual(os.environ.get("OTHER_TEST_KEY"), "loaded-value")
        finally:
            os.environ.pop(key, None)
            os.environ.pop("OTHER_TEST_KEY", None)


class SecretRedactionTest(unittest.TestCase):
    def test_filter_redacts_configured_secret_and_bearer_tokens(self):
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="failed api_key=supersecretvalue Bearer abcdefghij",
            args=(),
            exc_info=None,
        )
        filt = SecretRedactionFilter(secrets=("supersecretvalue",))
        self.assertTrue(filt.filter(record))
        message = record.getMessage()
        self.assertNotIn("supersecretvalue", message)
        self.assertNotIn("abcdefghij", message)
        self.assertIn("***REDACTED***", message)


    def test_filter_redacts_exception_arguments(self):
        secret = "fake-exception-secret"
        exc = RuntimeError(f"upstream failed api_key={secret} Bearer tokenvalue")
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="operation failed",
            args=(),
            exc_info=(RuntimeError, exc, None),
        )
        filt = SecretRedactionFilter(secrets=(secret,))
        self.assertTrue(filt.filter(record))
        self.assertNotIn(secret, record.getMessage())
        self.assertNotIn(secret, str(record.exc_info[1]))
        self.assertNotIn("tokenvalue", str(record.exc_info[1]))
        self.assertIn("***REDACTED***", str(record.exc_info[1]))

    def test_configure_logging_updates_secrets_without_duplicate_handlers(self):
        configure_logging(secrets=("first-fake-secret",))
        root = logging.getLogger()
        marked = [
            handler
            for handler in root.handlers
            if getattr(handler, "_liquidity_sentinel_handler", False)
        ]
        self.assertEqual(len(marked), 1)
        handler = marked[0]
        old_stream = handler.stream
        stream = io.StringIO()
        handler.stream = stream
        try:
            configure_logging(secrets=("second-fake-secret",))
            marked_after = [
                item
                for item in root.handlers
                if getattr(item, "_liquidity_sentinel_handler", False)
            ]
            self.assertEqual(len(marked_after), 1)
            self.assertIs(marked_after[0], handler)
            try:
                raise RuntimeError("boom second-fake-secret")
            except RuntimeError:
                exc_info = sys.exc_info()
            record = logging.LogRecord(
                name="test",
                level=logging.INFO,
                pathname=__file__,
                lineno=1,
                msg="failed second-fake-secret",
                args=(),
                exc_info=exc_info,
            )
            handler.handle(record)
            output = stream.getvalue()
        finally:
            handler.stream = old_stream
            configure_logging(secrets=())
        self.assertNotIn("second-fake-secret", output)
        self.assertNotIn("first-fake-secret", output)
        self.assertIn("***REDACTED***", output)

if __name__ == "__main__":
    unittest.main()


