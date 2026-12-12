"""Command-line interface. Run from the project root, e.g.:

    python -m app.ui.cli check-env
    python -m app.ui.cli ping-coingecko
    python -m app.ui.cli check-openrouter
    python -m app.ui.cli check-openrouter-tools

Commands print whether keys/environment are present, but never key values.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from ..agent import ToolCallingAgent, ToolRegistry, make_echo_check_tool
from ..api import CoinGeckoClient, OpenRouterClient, extract_text_content
from ..agent.market_agent import run_market_agent
from ..agent.risk_tools import build_risk_registry
from ..config import Settings
from ..data import normalize_onchain_token_price
from ..errors import ApiError, ConfigurationError, LiquiditySentinelError
from ..logging_setup import configure_logging, redact_secrets, redact_data

logger = logging.getLogger(__name__)


def _snippet(text: object, limit: int = 300) -> str:
    cleaned = " ".join(str(text).split())
    return cleaned[:limit]


def _redacted(text: object, settings: Settings | None = None) -> str:
    """Redact known secret values before text reaches print/stderr."""
    secrets: tuple[str | None, ...] = ()
    if settings is not None:
        secrets = (settings.openrouter_api_key, settings.coingecko_api_key)
    return redact_secrets(str(text), secrets)

def _coingecko_client(settings: Settings) -> CoinGeckoClient:
    return CoinGeckoClient(
        settings.require_coingecko_api_key(),
        base_url=settings.coingecko_base_url,
        timeout=settings.request_timeout_seconds,
    )


def _openrouter_client(settings: Settings) -> OpenRouterClient:
    return OpenRouterClient(
        settings.require_openrouter_api_key(),
        base_url=settings.openrouter_base_url,
        timeout=max(settings.request_timeout_seconds, 30.0),
        http_referer=settings.openrouter_http_referer,
        title=settings.openrouter_title,
    )


def cmd_check_env(settings: Settings) -> int:
    print(f"python={sys.version.split()[0]}")
    print(f"env_file_present={Path('.env').is_file()}")
    print(f"OPENROUTER_API_KEY_present={bool(settings.openrouter_api_key)}")
    print(f"COINGECKO_API_KEY_present={bool(settings.coingecko_api_key)}")
    print(f"openrouter_model={settings.openrouter_model}")
    print(f"openrouter_base_url={settings.openrouter_base_url}")
    print(f"coingecko_base_url={settings.coingecko_base_url}")
    return 0


def cmd_ping_coingecko(settings: Settings) -> int:
    try:
        message = _coingecko_client(settings).ping()
    except ConfigurationError as exc:
        print(f"CoinGecko ping not executed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(f"CoinGecko ping failed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 1
    print(f"CoinGecko ping OK: {message}")
    return 0


def cmd_solana_token_price(settings: Settings, address: str) -> int:
    try:
        raw = _coingecko_client(settings).get_solana_token_price(address)
        price = normalize_onchain_token_price(raw, network="solana", address=address)
    except ConfigurationError as exc:
        print(f"CoinGecko request not executed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 2
    except (ApiError, ValueError) as exc:
        print(f"CoinGecko token price failed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 1
    print(f"network=solana")
    print(f"token_address={price.address}")
    print(f"price_usd={price.price_usd}")
    print(f"price_change_percentage_24h={price.price_change_percentage_24h}")
    print("Data by CoinGecko API")
    return 0


def cmd_check_openrouter(settings: Settings) -> int:
    try:
        client = _openrouter_client(settings)
        models = client.list_models()
        print(f"openrouter_models_count={len(models)}")
        free_entry = next((m for m in models if m.get("id") == "openrouter/free"), None)
        if free_entry is None:
            print("openrouter_free_listed=False (expected: it is a router, not a concrete model)")
        else:
            supported = free_entry.get("supported_parameters") or []
            print(f"openrouter_free_listed=True tools_supported={'tools' in supported}")
        response = client.chat_completion(
            messages=[
                {"role": "user", "content": "Reply with exactly: LIQUIDITY_SENTINEL_OK"},
            ],
            model=settings.openrouter_model,
            temperature=0.0,
            max_tokens=512,
        )
    except ConfigurationError as exc:
        print(f"OpenRouter check not executed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(f"OpenRouter check failed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 1
    message = (response.get("choices") or [{}])[0].get("message") or {}
    reply_text = extract_text_content(message.get("content"))
    print(f"openrouter_response_model={response.get('model')}")
    if not reply_text:
        finish_reason = ((response.get("choices") or [{}])[0] or {}).get("finish_reason")
        print(f"OpenRouter chat returned no text content (finish_reason={finish_reason})", file=sys.stderr)
        return 1
    print(f"openrouter_reply={_snippet(_redacted(reply_text, settings))}")
    return 0


def cmd_check_openrouter_tools(settings: Settings) -> int:
    recorded: list[str] = []
    try:
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        agent = ToolCallingAgent(_openrouter_client(settings), registry, model=settings.openrouter_model)
        final = agent.run(
            "Call the echo_check tool exactly once with message 'ping', "
            "then confirm what it echoed."
        )
    except ConfigurationError as exc:
        print(f"OpenRouter tool check not executed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 2
    except (ApiError, LiquiditySentinelError, ValueError) as exc:
        print(f"OpenRouter tool check failed: {_redacted(str(exc), settings)}", file=sys.stderr)
        return 1
    tool_called = bool(recorded)
    print(f"tool_called={str(tool_called).lower()}")
    print(f"tool_echo_values={recorded}")
    print(f"final_reply={_snippet(_redacted(final, settings))}")
    if not tool_called:
        print("Tool calling was not demonstrated in this run (model answered without tools).", file=sys.stderr)
        return 1
    return 0


def cmd_market_scan(settings, limit):
    try:
        registry = build_risk_registry(
            _coingecko_client(settings)
        )

        result = registry.call(
            "get_trending_pools",
            {"limit": limit},
        )

        print(_redacted(
            json.dumps(result, indent=2, allow_nan=False),
            settings,
        ))

        return 0

    except (LiquiditySentinelError, ValueError) as exc:
        print(_redacted(exc, settings), file=sys.stderr)
        return 1


def cmd_market_analyze(settings, prompt):
    try:
        result = run_market_agent(
            _openrouter_client(settings),
            _coingecko_client(settings),
            prompt,
            model=settings.openrouter_model,
        )

        print(json.dumps(redact_data(result, (settings.openrouter_api_key, settings.coingecko_api_key)), indent=2, allow_nan=False))

        return 0

    except (LiquiditySentinelError, ValueError) as exc:
        if hasattr(exc, "agent_trace"):
            data = {"status": "failed", "error": str(exc), "agent_trace": exc.agent_trace,
                    "evidence": getattr(exc, "evidence", [])}
            print(json.dumps(redact_data(data, (settings.openrouter_api_key, settings.coingecko_api_key)),
                             indent=2, allow_nan=False))
        print(_redacted(exc, settings), file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="liquidity-sentinel", description="Liquidity Sentinel AI (stage 01 checks)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-env", help="Print environment presence flags (never secret values)")
    sub.add_parser("ping-coingecko", help="Call the real CoinGecko Pro /ping endpoint")
    price = sub.add_parser("solana-token-price", help="Get a real Solana token price via CoinGecko onchain endpoint")
    price.add_argument("--address", required=True, help="Solana token (mint) address")
    sub.add_parser("check-openrouter", help="List OpenRouter models and make one free-model chat call")
    sub.add_parser("check-openrouter-tools", help="Verify real tool calling with a harmless local echo tool")
    scan = sub.add_parser(
        "market-scan",
        help="Scan real Solana trending pools without AI",
    )
    scan.add_argument("--limit", type=int, default=5)

    analyze = sub.add_parser(
        "market-analyze",
        help="Run the AI market agent with evidence",
    )
    analyze.add_argument("--prompt", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.from_env()
    except ConfigurationError as exc:
        print(f"Configuration error: {_redacted(str(exc))}", file=sys.stderr)
        return 2
    configure_logging(secrets=(settings.openrouter_api_key, settings.coingecko_api_key))
    if args.command == "market-scan":
        return cmd_market_scan(settings, args.limit)

    if args.command == "market-analyze":
        return cmd_market_analyze(settings, args.prompt)

    if args.command == "check-env":
        return cmd_check_env(settings)
    if args.command == "ping-coingecko":
        return cmd_ping_coingecko(settings)
    if args.command == "solana-token-price":
        return cmd_solana_token_price(settings, args.address)
    if args.command == "check-openrouter":
        return cmd_check_openrouter(settings)
    if args.command == "check-openrouter-tools":
        return cmd_check_openrouter_tools(settings)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())


