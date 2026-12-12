"""Official CoinGecko Pro API client (standard library only).

Base URL: https://pro-api.coingecko.com/api/v3
Authentication: the x-cg-pro-api-key header (never a query string).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlencode

from ..errors import ConfigurationError, InvalidResponseError
from ._http import Transport, default_transport, request_json


class CoinGeckoClient:
    """Minimal client prepared for Liquidity Sentinel endpoints."""

    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str = "https://pro-api.coingecko.com/api/v3",
        timeout: float = 15.0,
        transport: Transport | None = None,
        max_retries: int = 1,
        retry_delay_seconds: float = 0.5,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ConfigurationError(
                "COINGECKO_API_KEY is not set. Set it in the process "
                "environment or in a local .env file (see .env.example). "
                "Do not paste the key into chat."
            )
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)
        self._transport = transport or default_transport
        self._max_retries = int(max_retries)
        self._retry_delay_seconds = float(retry_delay_seconds)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        query = f"?{urlencode(clean_params)}" if clean_params else ""
        url = f"{self._base_url}/{path.lstrip('/')}{query}"
        headers = {"Accept": "application/json", "x-cg-pro-api-key": self._api_key}
        return request_json(
            self._transport,
            "GET",
            url,
            headers,
            timeout=self._timeout,
            max_retries=self._max_retries,
            retry_delay_seconds=self._retry_delay_seconds,
            endpoint_label=path,
        )

    def ping(self) -> str:
        """Call GET /ping and return the service status message."""
        result = self._get("ping")
        if not isinstance(result, dict) or not isinstance(result.get("gecko_says"), str):
            raise InvalidResponseError("CoinGecko ping response did not contain gecko_says", endpoint="ping")
        return result["gecko_says"]

    def get_onchain_token_price(
        self,
        token_address: str,
        *,
        network: str = "solana",
        include_24hr_price_change: bool = True,
    ) -> Any:
        """GET /onchain/simple/networks/{network}/token_price/{address}."""
        if not token_address or not token_address.strip():
            raise ValueError("token_address must not be empty")
        path = (
            f"onchain/simple/networks/{quote(network, safe='')}"
            f"/token_price/{quote(token_address.strip(), safe='')}"
        )
        return self._get(path, params={"include_24hr_price_change": "true" if include_24hr_price_change else "false"})

    def get_solana_token_price(self, token_address: str) -> Any:
        """Convenience wrapper for the Solana network id from the Builder Kit."""
        return self.get_onchain_token_price(token_address, network="solana")

    def get_token_info(self, token_address: str, *, network: str = "solana") -> Any:
        """GET /onchain/networks/{network}/tokens/{address}/info."""
        if not token_address or not token_address.strip():
            raise ValueError("token_address must not be empty")
        path = f"onchain/networks/{quote(network, safe='')}/tokens/{quote(token_address.strip(), safe='')}/info"
        return self._get(path)

    def get_trending_pools(self, *, network: str = "solana") -> Any:
        """GET /onchain/networks/{network}/trending_pools."""
        return self._get(f"onchain/networks/{quote(network, safe='')}/trending_pools")

    def get_pool(self, pool_address: str, *, network: str = "solana") -> Any:
        """Official exact-address endpoint; no trending fallback."""
        if not isinstance(pool_address, str) or not pool_address.strip():
            raise ValueError("pool_address must not be empty")
        return self._get(f"onchain/networks/{quote(network, safe='')}/pools/{quote(pool_address.strip(), safe='')}")
