"""Real CoinGecko market tools for Liquidity Sentinel AI."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timezone

from ..api.coingecko import CoinGeckoClient
from ..data.normalize import normalize_onchain_token_price
from .tools import ToolRegistry, ToolSpec


SOURCE = "CoinGecko API"
NETWORK = "solana"


def _timestamp():
    return datetime.now(timezone.utc).isoformat()


def _address(value):
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

    if not isinstance(value, str):
        raise ValueError("Invalid Solana address")

    value = value.strip()

    if not 32 <= len(value) <= 44:
        raise ValueError("Invalid Solana address length")

    number = 0

    for char in value:
        if char not in alphabet:
            raise ValueError("Invalid Solana Base58 address")
        number = number * 58 + alphabet.index(char)

    leading = len(value) - len(value.lstrip("1"))
    size = leading + (number.bit_length() + 7) // 8

    if size != 32:
        raise ValueError("Solana address must decode to 32 bytes")

    return value


def _number(value, nonnegative=False):
    if value is None:
        return None

    if isinstance(value, bool):
        raise ValueError("Invalid numeric market data")

    number = float(value)

    if not math.isfinite(number):
        raise ValueError("Non-finite market data")

    if nonnegative and number < 0:
        raise ValueError("Negative market data")

    return number


def _attributes(raw):
    if not isinstance(raw, Mapping):
        raise ValueError("Invalid CoinGecko response")

    data = raw.get("data")

    if not isinstance(data, Mapping):
        raise ValueError("Missing CoinGecko data")

    attributes = data.get("attributes")

    if not isinstance(attributes, Mapping):
        raise ValueError("Missing CoinGecko attributes")

    return attributes


def _pool_record(item):
    if not isinstance(item, Mapping):
        raise ValueError("Invalid pool record")

    a = item.get("attributes")

    if not isinstance(a, Mapping):
        raise ValueError("Missing pool attributes")

    volume = a.get("volume_usd")

    if volume is None:
        volume = {}
    elif not isinstance(volume, Mapping):
        raise ValueError("Invalid volume data")

    if a.get("name") is not None and not isinstance(a.get("name"), str):
        raise ValueError("Invalid pool name")
    return {
        "name": a.get("name"),
        "address": _address(a.get("address")),
        "liquidity_usd": _number(
            a.get("reserve_in_usd"),
            nonnegative=True,
        ),
        "volume_24h_usd": _number(
            volume.get("h24"),
            nonnegative=True,
        ),
    }


def build_market_registry(client: CoinGeckoClient):
    registry = ToolRegistry()

    def token_price(args):
        address = _address(args["token_address"])
        raw = client.get_solana_token_price(address)

        result = normalize_onchain_token_price(
            raw,
            network=NETWORK,
            address=address,
        )

        if result.price_usd < 0:
            raise ValueError("Invalid negative token price")

        return {
            **asdict(result),
            "source": SOURCE,
            "retrieved_at_utc": _timestamp(),
        }

    def token_info(args):
        address = _address(args["token_address"])

        raw = client.get_token_info(
            address,
            network=NETWORK,
        )

        a = _attributes(raw)

        if a.get("address") != address:
            raise ValueError("Token address mismatch")

        fields = (
            "address",
            "name",
            "symbol",
            "decimals",
            "developer_holding_percentage",
            "freeze_authority",
            "mint_authority",
            "is_honeypot",
            "gt_score",
            "gt_verified",
        )

        token = {key: a.get(key) for key in fields}
        for key in ("name", "symbol", "freeze_authority", "mint_authority"):
            if token[key] is not None and not isinstance(token[key], str):
                raise ValueError("Invalid token metadata type")
        for key in ("gt_verified",):
            if token[key] is not None and not isinstance(token[key], bool):
                raise ValueError("Invalid token metadata type")
        if token["is_honeypot"] not in (None, "unknown", True, False) or isinstance(token["is_honeypot"], (int, float)) and not isinstance(token["is_honeypot"], bool):
            raise ValueError("Invalid honeypot status")
        for key in ("gt_score", "developer_holding_percentage"):
            token[key] = _number(token[key], nonnegative=True)
            if token[key] is not None and token[key] > 100:
                raise ValueError("Invalid percentage or score")
        if token["decimals"] is not None and (isinstance(token["decimals"], bool) or not isinstance(token["decimals"], int) or not 0 <= token["decimals"] <= 255):
            raise ValueError("Invalid token decimals")
        return {
            "network": NETWORK,
            "token": token,
            "source": SOURCE,
            "retrieved_at_utc": _timestamp(),
        }

    def fetch_pools():
        raw = client.get_trending_pools(network=NETWORK)

        if not isinstance(raw, Mapping):
            raise ValueError("Invalid pool response")

        data = raw.get("data")

        if not isinstance(data, list):
            raise ValueError("Missing pool list")

        return data

    def trending_pools(args):
        limit = args.get("limit", 5)

        if not 1 <= limit <= 20:
            raise ValueError("Pool limit must be 1 to 20")

        data = fetch_pools()

        return {
            "network": NETWORK,
            "pools": [
                _pool_record(item)
                for item in data[:limit]
            ],
            "source": SOURCE,
            "retrieved_at_utc": _timestamp(),
        }

    def analyze_pool(args):
        address = _address(args["pool_address"])

        raw = client.get_pool(address, network=NETWORK)
        if not isinstance(raw, Mapping) or not isinstance(raw.get("data"), Mapping):
            raise ValueError("Requested pool data unavailable")
        item = raw["data"]
        if _attributes(raw).get("address") != address:
            raise ValueError("Pool address mismatch")
        pool = _pool_record(item)
        liquidity = pool["liquidity_usd"]
        volume = pool["volume_24h_usd"]

        ratio = None

        if liquidity is not None and liquidity > 0:
            if volume is not None:
                ratio = volume / liquidity

                if not math.isfinite(ratio):
                    raise ValueError("Invalid turnover ratio")

        return {
            **pool,
            "network": NETWORK,
            "volume_to_reserve_24h": ratio,
            "source": SOURCE,
            "retrieved_at_utc": _timestamp(),
            "scope": "exact pool address",
            "limitation": (
                "Turnover ratio alone does not establish "
                "fraud, price impact or future risk."
            ),
        }

    def schema(properties, required):
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }

    token_schema = schema(
        {"token_address": {"type": "string"}},
        ["token_address"],
    )

    registry.register(ToolSpec(
        name="get_solana_token_price",
        handler=token_price,
        validator=lambda args: _address(args["token_address"]),
        description="Get real Solana token USD price from CoinGecko.",
        parameters=token_schema,
    ))

    registry.register(ToolSpec(
        name="get_solana_token_info",
        handler=token_info,
        validator=lambda args: _address(args["token_address"]),
        description="Get real Solana token metadata and risk indicators.",
        parameters=token_schema,
    ))

    registry.register(ToolSpec(
        name="get_trending_pools",
        handler=trending_pools,
        description="Get current trending Solana liquidity pools.",
        parameters=schema(
            {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
            [],
        ),
    ))

    registry.register(ToolSpec(
        name="analyze_pool_liquidity",
        handler=analyze_pool,
        validator=lambda args: _address(args["pool_address"]),
        description=(
            "Calculate volume-to-reserve ratio for a pool "
            "by its exact Solana address."
        ),
        parameters=schema(
            {"pool_address": {"type": "string"}},
            ["pool_address"],
        ),
    ))

    return registry
