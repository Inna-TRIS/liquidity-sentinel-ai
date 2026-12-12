"""Offline HTTP and security tests for the local dashboard."""

import json
import re
import threading
import unittest

from http.client import HTTPConnection
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.ui import server as web
from app.api.coingecko import CoinGeckoClient


SOL = "So11111111111111111111111111111111111111112"


class DashboardServerTests(unittest.TestCase):

    def setUp(self):
        self.settings = SimpleNamespace(
            coingecko_api_key="test-secret-coingecko",
            openrouter_api_key="test-secret-openrouter",
            openrouter_model="openrouter/free",
        )

        self.market = Mock(spec=CoinGeckoClient)

        self.market.get_trending_pools.return_value = {
            "data": [{
                "attributes": {
                    "name": "Test pool",
                    "address": SOL,
                    "reserve_in_usd": "10000",
                    "volume_usd": {"h24": "50000"},
                }
            }]
        }

        self.market.get_solana_token_price.return_value = {
            "data": {
                "attributes": {
                    "token_prices": {SOL: "50"}
                }
            }
        }

        self.market.get_token_info.return_value = {
            "data": {
                "attributes": {
                    "address": SOL,
                    "name": "Wrapped SOL",
                    "symbol": "SOL",
                }
            }
        }

        self.market.get_pool.return_value = {"data": self.market.get_trending_pools.return_value["data"][0]}

        patcher = patch.object(
            web,
            "_coingecko_client",
            return_value=self.market,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = patch.object(web, "_openrouter_client")
        self.ai = patcher.start()
        self.addCleanup(patcher.stop)

        self.server = web.create_server(
            self.settings,
            port=0,
            enable_ai=False,
        )

        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.stop_server)

        status, headers, body = self.request("GET", "/")

        self.assertEqual(status, 200)

        match = re.search(
            r'const sessionToken = "([^"]+)";',
            body,
        )
        self.assertIsNotNone(match)
        self.token = match.group(1)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = HTTPConnection(
            "127.0.0.1",
            self.port,
            timeout=5,
        )

        try:
            conn.request(
                method,
                path,
                body=body,
                headers=headers or {},
            )

            response = conn.getresponse()

            return (
                response.status,
                dict(response.getheaders()),
                response.read().decode("utf-8"),
            )

        finally:
            conn.close()

    def post(self, path, payload, overrides=None, raw=None):
        headers = {
            "Origin": self.origin,
            "X-Session-Token": self.token,
            "Content-Type": "application/json",
        }

        headers.update(overrides or {})

        status, _, body = self.request(
            "POST",
            path,
            body=json.dumps(payload) if raw is None else raw,
            headers=headers,
        )

        return status, json.loads(body)

    def test_dashboard_and_security_headers(self):
        status, headers, body = self.request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn("Liquidity Sentinel AI", body)
        self.assertNotIn("__SESSION_TOKEN__", body)
        self.assertNotIn("test-secret-coingecko", body)
        self.assertNotIn("test-secret-openrouter", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("Content-Security-Policy", headers)

    def test_dashboard_query_string(self):
        status, _, _ = self.request(
            "GET", "/?utm_source=chatgpt.com"
        )
        self.assertEqual(status, 200)

    def test_invalid_public_origin(self):
        for origin in (
            "http://liquidity.example.com",
            "https://liquidity.example.com/path",
        ):
            with self.subTest(origin=origin):
                with self.assertRaises(ValueError):
                    web.create_server(
                        self.settings,
                        port=0,
                        public_origin=origin,
                    )

    def test_public_https_mode(self):
        origin = "https://liquidity.example.com"
        host = "liquidity.example.com"

        public = web.create_server(
            self.settings,
            port=0,
            public_origin=origin,
        )

        thread = threading.Thread(
            target=public.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )

        previous = (self.port, self.origin, self.token)
        thread.start()

        try:
            self.port = public.server_port
            self.origin = origin

            status, _, _ = self.request("GET", "/")
            self.assertEqual(status, 403)

            status, _, body = self.request(
                "GET", "/", headers={"Host": host}
            )
            self.assertEqual(status, 200)

            match = re.search(
                r'const sessionToken = "([^"]+)";',
                body,
            )
            self.assertIsNotNone(match)
            self.token = match.group(1)

            status, _ = self.post(
                "/api/scan",
                {"limit": 1},
                {"Host": host, "Origin": "https://wrong.example"},
            )
            self.assertEqual(status, 403)
            self.market.get_trending_pools.assert_not_called()

            status, _ = self.post(
                "/api/scan",
                {"limit": 1},
                {"Host": host},
            )
            self.assertEqual(status, 200)

        finally:
            self.port, self.origin, self.token = previous
            public.shutdown()
            thread.join(timeout=3)
            public.server_close()

    def test_unknown_route(self):
        status, _, _ = self.request("GET", "/unknown")
        self.assertEqual(status, 404)

    def test_invalid_host_rejected(self):
        status, _, _ = self.request(
            "GET",
            "/",
            headers={"Host": "invalid.example"},
        )
        self.assertEqual(status, 403)

    def test_invalid_origin_rejected(self):
        status, _ = self.post(
            "/api/scan",
            {"limit": 1},
            {"Origin": "https://invalid.example"},
        )
        self.assertEqual(status, 403)
        self.market.get_trending_pools.assert_not_called()

    def test_invalid_session_rejected(self):
        status, _ = self.post(
            "/api/scan",
            {"limit": 1},
            {"X-Session-Token": "invalid"},
        )
        self.assertEqual(status, 403)
        self.market.get_trending_pools.assert_not_called()

    def test_wrong_content_type_rejected(self):
        status, _ = self.post(
            "/api/scan",
            {},
            {"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)

    def test_invalid_json_rejected(self):
        status, _ = self.post(
            "/api/scan",
            {},
            raw="{invalid",
        )
        self.assertEqual(status, 400)

    def test_valid_market_scan(self):
        status, result = self.post(
            "/api/scan",
            {"limit": 1},
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(result["pools"]), 1)
        self.assertEqual(
            result["pools"][0]["liquidity_usd"],
            10000.0,
        )

    def test_invalid_market_limit(self):
        status, _ = self.post(
            "/api/scan",
            {"limit": 999},
        )
        self.assertEqual(status, 400)
        self.market.get_trending_pools.assert_not_called()

    def test_token_analysis(self):
        status, result = self.post(
            "/api/token",
            {"token_address": SOL},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            result["price_analysis"]["price_usd"],
            50.0,
        )
        self.assertEqual(
            result["token_info"]["token"]["address"],
            SOL,
        )

    def test_stress_calculation(self):
        status, result = self.post(
            "/api/stress",
            {
                "pool_address": SOL,
                "liquidity_drop_pct": 35,
            },
        )
        self.assertEqual(status, 200)
        self.assertAlmostEqual(
            result["scenarios"][0]["stressed_liquidity_usd"],
            6500.0,
        )
        self.assertFalse(result["is_forecast"])

    def test_busy_operation_returns_503_but_dashboard_stays_available(self):
        self.server.operation_slot.acquire()
        try:
            status, result = self.post("/api/scan", {"limit": 1})
            self.assertEqual(status, 503)
            self.assertIn("busy", result["error"].lower())
            self.assertEqual(self.request("GET", "/")[0], 200)
            self.market.get_trending_pools.assert_not_called()
        finally:
            self.server.operation_slot.release()

    def test_connection_workers_have_no_waiting_queue(self):
        for _ in range(4): self.server._slots.acquire()
        try:
            self.assertEqual(self.request("GET", "/")[0], 503)
        finally:
            for _ in range(4): self.server._slots.release()
        self.assertEqual(self.server._workers._max_workers, 4)
        self.assertEqual(self.request("GET", "/")[0], 200)

    def test_upstream_timeout_maps_to_504_and_releases_slot(self):
        from app.errors import ApiTimeoutError
        self.market.get_trending_pools.side_effect = ApiTimeoutError("Deadline exceeded")
        self.assertEqual(self.post("/api/scan", {"limit": 1})[0], 504)
        self.market.get_trending_pools.side_effect = None
        self.assertEqual(self.post("/api/scan", {"limit": 1})[0], 200)

    def test_budget_exhaustion_maps_to_429(self):
        from app.errors import RateLimitError
        self.market.get_trending_pools.side_effect = RateLimitError("Budget exhausted", status_code=429)
        self.assertEqual(self.post("/api/scan", {"limit": 1})[0], 429)

    def test_real_concurrent_operation_is_rejected_without_blocking_get(self):
        entered, release = threading.Event(), threading.Event()
        original = self.market.get_trending_pools.return_value
        def wait_for_release(**kwargs):
            entered.set()
            if not release.wait(2): raise RuntimeError("Test synchronization failed")
            return original
        self.market.get_trending_pools.side_effect = wait_for_release
        responses = []
        thread = threading.Thread(target=lambda: responses.append(self.post("/api/scan", {"limit": 1})))
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.post("/api/scan", {"limit": 1})[0], 503)
            self.assertEqual(self.request("GET", "/")[0], 200)
        finally:
            release.set()
            thread.join(3)
        self.assertEqual(responses[0][0], 200)
        self.assertEqual(self.market.get_trending_pools.call_count, 1)

    def test_incomplete_headers_cannot_hold_connection_worker(self):
        import socket
        with patch.object(web, "READ_TIMEOUT_SECONDS", 0.05):
            connection = socket.create_connection(("127.0.0.1", self.port), timeout=1)
            try:
                connection.sendall(b"GET / HTTP/1.1\r\nHost: ")
                self.assertEqual(connection.recv(1024), b"")
            finally:
                connection.close()
        self.assertEqual(self.request("GET", "/")[0], 200)

    def test_disabled_ai_does_not_call_provider(self):
        status, _ = self.post(
            "/api/analyze",
            {"prompt": "Analyze SOL"},
        )
        self.assertEqual(status, 503)
        self.ai.assert_not_called()


    def test_enabled_ai_end_to_end(self):
        model = self.ai.return_value

        model.chat_completion.side_effect = [
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "test_call_1",
                            "type": "function",
                            "function": {
                                "name": "get_solana_token_price",
                                "arguments": json.dumps({
                                    "token_address": SOL
                                }),
                            },
                        }],
                    }
                }]
            },
            {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"facts": [{"evidence_id": "E1", "path": "/price_usd"}], "interpretations": []}),
                    }
                }]
            },
        ]

        enabled = web.create_server(
            self.settings,
            port=0,
            enable_ai=True,
        )

        thread = threading.Thread(
            target=enabled.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )

        previous = (self.port, self.origin, self.token)

        thread.start()

        try:
            self.port = enabled.server_port
            self.origin = f"http://127.0.0.1:{self.port}"

            status, _, body = self.request("GET", "/")
            self.assertEqual(status, 200)

            match = re.search(
                r'const sessionToken = "([^"]+)";',
                body,
            )

            self.assertIsNotNone(match)
            self.token = match.group(1)

            status, _ = self.post(
                "/api/analyze",
                {"prompt": "   "},
            )

            self.assertEqual(status, 400)
            self.ai.assert_not_called()

            status, result = self.post(
                "/api/analyze",
                {"prompt": "Analyze SOL price"},
            )

            self.assertEqual(status, 200)
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["tool_calls_count"], 1)

            self.assertEqual(result["facts"][0]["value"], 50.0)
            self.assertIn("Verified tool data", result["analysis"])

            evidence = result["evidence"][0]

            self.assertEqual(
                evidence["tool"],
                "get_solana_token_price",
            )

            self.assertEqual(
                evidence["result"]["price_usd"],
                50.0,
            )

            self.assertEqual(
                model.chat_completion.call_count,
                2,
            )

            self.market.get_solana_token_price.assert_called_once_with(
                SOL
            )

        finally:
            self.port, self.origin, self.token = previous
            enabled.shutdown()
            thread.join(timeout=3)
            enabled.server_close()


if __name__ == "__main__":
    unittest.main()
