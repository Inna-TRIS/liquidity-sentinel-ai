"""Normalize external payloads into small typed records.

Supported shapes are handled defensively; unknown fields are ignored and
missing required numeric values raise ValueError naming the field. No
values are invented: an absent optional field stays None.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping


def _to_float(value: Any, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"Field {field_name!r} is not a numeric value")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Field {field_name!r} is not a number: {value!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"Field {field_name!r} is not finite")
    return number


@dataclass(frozen=True)
class MarketCoin:
    id: str
    current_price: float
    symbol: str | None = None
    name: str | None = None
    market_cap: float | None = None
    total_volume: float | None = None
    price_change_percentage_24h: float | None = None
    last_updated: str | None = None


def normalize_market_coin(raw: Mapping[str, Any]) -> MarketCoin:
    """Normalize one /coins/markets-style item."""
    if not isinstance(raw, Mapping):
        raise TypeError("market coin payload must be a mapping")
    coin_id = raw.get("id")
    if not isinstance(coin_id, str) or not coin_id.strip():
        raise ValueError("Field 'id' is required and must be a non-empty string")
    current_price = _to_float(raw.get("current_price"), "current_price")
    if current_price is None:
        raise ValueError("Field 'current_price' is required")
    return MarketCoin(
        id=coin_id.strip(),
        current_price=current_price,
        symbol=raw.get("symbol") if isinstance(raw.get("symbol"), str) else None,
        name=raw.get("name") if isinstance(raw.get("name"), str) else None,
        market_cap=_to_float(raw.get("market_cap"), "market_cap"),
        total_volume=_to_float(raw.get("total_volume"), "total_volume"),
        price_change_percentage_24h=_to_float(
            raw.get("price_change_percentage_24h"), "price_change_percentage_24h"
        ),
        last_updated=raw.get("last_updated") if isinstance(raw.get("last_updated"), str) else None,
    )


@dataclass(frozen=True)
class TokenPrice:
    network: str
    address: str
    price_usd: float
    price_change_percentage_24h: float | None = None


def _price_candidates(raw: Any) -> list[Mapping[str, Any]]:
    if isinstance(raw, Mapping):
        data = raw.get("data", raw)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, Mapping)]
        if isinstance(data, Mapping):
            return [data]
        return []
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, Mapping)]
    return []


def normalize_onchain_token_price(raw: Any, *, network: str, address: str) -> TokenPrice:
    """Normalize an onchain token_price response for one requested token.

    The official CoinGecko shape is supported first:
    data.attributes.token_prices maps each exact contract address to its
    USD price, and data.attributes.h24_price_change_percentage maps the
    same addresses to the 24h change. Lookup is by exact, case-sensitive
    address match (Solana addresses are Base58, so differently cased
    symbols denote a different token). Another token's price is never
    substituted and addressless entries are never accepted; the simpler
    list/direct shapes require an explicit matching address field too.
    """
    if not isinstance(address, str) or not address.strip():
        raise ValueError("address must be a non-empty string")
    requested_address = address.strip()
    if not isinstance(network, str) or not network.strip():
        raise ValueError("network must be a non-empty string")
    network_id = network.strip()

    data = raw.get("data") if isinstance(raw, Mapping) else None
    attributes = data.get("attributes") if isinstance(data, Mapping) else None
    if isinstance(attributes, Mapping):
        token_prices = attributes.get("token_prices")
        if not isinstance(token_prices, Mapping):
            raise ValueError(
                "Official CoinGecko token price response did not contain "
                "attributes.token_prices"
            )
        if requested_address not in token_prices:
            raise ValueError(
                f"Token price response did not contain a price for "
                f"requested address {requested_address!r} on network {network_id!r}"
            )
        price = _to_float(
            token_prices.get(requested_address), "attributes.token_prices"
        )
        if price is None:
            raise ValueError(
                "Token price response contained no price value for "
                f"requested address {requested_address!r}"
            )
        change = None
        change_by_address = attributes.get("h24_price_change_percentage")
        if isinstance(change_by_address, Mapping) and requested_address in change_by_address:
            change = _to_float(
                change_by_address.get(requested_address),
                "attributes.h24_price_change_percentage",
            )
        return TokenPrice(
            network=network_id,
            address=requested_address,
            price_usd=price,
            price_change_percentage_24h=change,
        )

    candidates = _price_candidates(raw)
    if not candidates:
        raise ValueError("Token price response contained no price entries")
    chosen = None
    for candidate in candidates:
        present = [
            candidate.get(key) for key in ("address", "token_address")
        ]
        present = [value for value in present if value is not None]
        if not present or any(not isinstance(value, str) for value in present):
            continue
        if len(set(present)) != 1:
            continue
        if present[0] == requested_address:
            chosen = candidate
            break
    if chosen is None:
        raise ValueError(
            f"Token price response did not contain an entry for requested "
            f"address {requested_address!r} on network {network_id!r}"
        )
    price = None
    for key in ("price_usd", "price", "current_price"):
        if chosen.get(key) is not None:
            price = _to_float(chosen.get(key), key)
            break
    if price is None:
        raise ValueError("Token price response contained no price value")
    change = None
    for key in ("price_change_percentage_24h", "price_change_24h_percentage", "price_change_percentage"):
        if chosen.get(key) is not None:
            change = _to_float(chosen.get(key), key)
            break
    return TokenPrice(
        network=network_id,
        address=requested_address,
        price_usd=price,
        price_change_percentage_24h=change,
    )
