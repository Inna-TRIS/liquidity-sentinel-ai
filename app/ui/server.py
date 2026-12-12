"""Local web dashboard server. Standard library only."""

from __future__ import annotations

import argparse
import hmac
import json
import secrets
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from ..config import Settings
from ..errors import LiquiditySentinelError
from ..logging_setup import configure_logging, redact_secrets
from ..agent.risk_tools import build_risk_registry
from ..agent.market_agent import run_market_agent
from .cli import _coingecko_client, _openrouter_client


HOST = "127.0.0.1"
PORT = 8765
MAX_BODY = 16384

DASHBOARD = Path(__file__).with_name("dashboard.html")


def create_server(settings, port=PORT, enable_ai=False,
                  public_origin=None):

    public_host = None

    if public_origin is not None:
        if not re.fullmatch(
            r"https://[a-z0-9]+(?:[a-z0-9.-]*[a-z0-9])?",
            public_origin,
        ):
            raise ValueError("Invalid public HTTPS origin")

        public_host = public_origin.removeprefix("https://")


    session_token = secrets.token_urlsafe(32)
    html = DASHBOARD.read_text(encoding="utf-8-sig")

    if html.count("__SESSION_TOKEN__") != 1:
        raise ValueError("Invalid dashboard session placeholder")

    html = html.replace(
        "__SESSION_TOKEN__",
        session_token,
    ).encode("utf-8")

    registry = build_risk_registry(
        _coingecko_client(settings)
    )

    def clean_error(exc):
        return redact_secrets(
            str(exc),
            (
                settings.coingecko_api_key,
                settings.openrouter_api_key,
            ),
        )

    class Handler(BaseHTTPRequestHandler):

        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def log_message(self, format, *args):
            pass

        def send_body(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; "
                "frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'"
            )
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status, value):
            body = json.dumps(
                value,
                ensure_ascii=True,
                allow_nan=False,
            ).encode("utf-8")

            self.send_body(
                status,
                body,
                "application/json; charset=utf-8",
            )

        def valid_host(self):
            expected = public_host or (
                f"{HOST}:{self.server.server_port}"
            )
            return self.headers.get_all("Host") == [expected]

        def do_GET(self):
            if not self.valid_host():
                self.send_json(403, {"error": "Invalid host"})
                return

            if self.path.partition("?")[0] == "/":
                self.send_body(
                    200,
                    html,
                    "text/html; charset=utf-8",
                )
                return

            self.send_json(404, {"error": "Not found"})

        def do_POST(self):
            if not self.valid_host():
                self.send_json(403, {"error": "Invalid host"})
                return

            expected = public_origin or (
                f"http://{HOST}:{self.server.server_port}"
            )

            if self.headers.get_all("Origin") != [expected]:
                self.send_json(403, {"error": "Invalid origin"})
                return

            supplied = self.headers.get(
                "X-Session-Token", ""
            )

            if not hmac.compare_digest(
                supplied.encode("utf-8"),
                session_token.encode("utf-8"),
            ):
                self.send_json(403, {"error": "Invalid session"})
                return

            if self.path not in (
                "/api/scan",
                "/api/token",
                "/api/stress",
                "/api/analyze",
            ):
                self.send_json(404, {"error": "Not found"})
                return

            if self.headers.get_content_type() != "application/json":
                self.send_json(415, {"error": "JSON required"})
                return

            if self.headers.get("Transfer-Encoding"):
                self.send_json(400, {"error": "Unsupported encoding"})
                return

            try:
                length = int(
                    self.headers.get("Content-Length", "0")
                )

                if not 1 <= length <= MAX_BODY:
                    raise ValueError("Invalid request size")

                payload = json.loads(
                    self.rfile.read(length)
                )

                if not isinstance(payload, dict):
                    raise ValueError("JSON object required")

            except (ValueError, UnicodeError):
                self.send_json(400, {"error": "Invalid request body"})
                return

            try:
                if self.path == "/api/scan":
                    result = registry.call(
                        "get_trending_pools",
                        payload,
                    )

                elif self.path == "/api/token":
                    price = registry.call(
                        "analyze_token_price",
                        payload,
                    )

                    info = registry.call(
                        "get_solana_token_info",
                        payload,
                    )

                    result = {
                        "price_analysis": price,
                        "token_info": info,
                    }

                elif self.path == "/api/stress":
                    result = registry.call(
                        "stress_test_pool",
                        payload,
                    )

                else:
                    if not enable_ai:
                        self.send_json(503, {
                            "error": (
                                "AI is disabled for this session. "
                                "Restart with --enable-ai."
                            )
                        })
                        return

                    prompt = payload.get("prompt")

                    if (
                        set(payload) != {"prompt"}
                        or not isinstance(prompt, str)
                        or not 1 <= len(prompt.strip()) <= 4000
                    ):
                        raise ValueError("Invalid analysis prompt")

                    result = run_market_agent(
                        _openrouter_client(settings),
                        _coingecko_client(settings),
                        prompt,
                        model=settings.openrouter_model,
                    )

                self.send_json(200, result)

            except (LiquiditySentinelError, ValueError) as exc:
                self.send_json(
                    400,
                    {"error": clean_error(exc)},
                )

            except Exception:
                self.send_json(
                    500,
                    {"error": "Internal server error"},
                )

    return HTTPServer((HOST, port), Handler)


def main():

    parser = argparse.ArgumentParser(
        description="Liquidity Sentinel AI local dashboard"
    )

    parser.add_argument(
        "--enable-ai",
        action="store_true",
        help="Enable external OpenRouter requests",
    )

    parser.add_argument(
        "--public-origin",
        default=None,
        help="Exact public HTTPS origin behind a reverse proxy",
    )

    args = parser.parse_args()
    settings = Settings.from_env()

    configure_logging(secrets=(
        settings.coingecko_api_key,
        settings.openrouter_api_key,
    ))

    try:
        server = create_server(
            settings,
            enable_ai=args.enable_ai,
            public_origin=args.public_origin,
        )

    except (LiquiditySentinelError, OSError, ValueError) as exc:
        print(redact_secrets(str(exc), (
            settings.coingecko_api_key,
            settings.openrouter_api_key,
        )))
        return 1

    print("LIQUIDITY_SENTINEL_SERVER_READY", flush=True)
    print(f"Dashboard: http://{HOST}:{PORT}", flush=True)
    print(f"AI enabled: {args.enable_ai}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    print("SERVER_STOPPED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
