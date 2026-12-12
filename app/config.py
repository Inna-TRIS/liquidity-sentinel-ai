"""Configuration loaded from environment variables and an optional local .env file.

Secret values are never included in repr() output or error messages.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .errors import ConfigurationError


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _presence(value: str | None) -> str:
    return "set" if value else "not set"


def load_env_file(path: str | Path) -> bool:
    """Load KEY=VALUE pairs from a local .env file.

    Existing process environment variables take precedence and are never
    overridden. Values are never printed. Returns True if the file existed.
    """
    env_path = Path(path)
    if not env_path.is_file():
        return False
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
    return True


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Keys may be None; require_*() raises a named error."""

    openrouter_api_key: str | None = None
    coingecko_api_key: str | None = None
    openrouter_model: str = "openrouter/free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    coingecko_base_url: str = "https://pro-api.coingecko.com/api/v3"
    openrouter_http_referer: str | None = None
    openrouter_title: str | None = None
    request_timeout_seconds: float = 15.0

    def __post_init__(self) -> None:
        try:
            timeout = float(self.request_timeout_seconds)
        except (TypeError, ValueError):
            raise ConfigurationError(
                "request_timeout_seconds must be a finite positive number"
            ) from None
        if not math.isfinite(timeout) or timeout <= 0:
            raise ConfigurationError(
                "request_timeout_seconds must be a finite positive number"
            )
        object.__setattr__(self, "request_timeout_seconds", timeout)
    def __repr__(self) -> str:
        return (
            "Settings("
            f"openrouter_api_key={_presence(self.openrouter_api_key)}, "
            f"coingecko_api_key={_presence(self.coingecko_api_key)}, "
            f"openrouter_model={self.openrouter_model!r}, "
            f"request_timeout_seconds={self.request_timeout_seconds!r})"
        )

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        env_file: str | Path | None = Path(".env"),
    ) -> "Settings":
        if environ is None:
            if env_file is not None:
                load_env_file(env_file)
            environ = os.environ
        timeout_raw = environ.get("REQUEST_TIMEOUT_SECONDS", "15")
        try:
            timeout = float(timeout_raw)
        except (TypeError, ValueError):
            raise ConfigurationError(
                "REQUEST_TIMEOUT_SECONDS must be a number"
            ) from None
        if not math.isfinite(timeout) or timeout <= 0:
            raise ConfigurationError(
                "REQUEST_TIMEOUT_SECONDS must be a finite positive number"
            )
        return cls(
            openrouter_api_key=_clean(environ.get("OPENROUTER_API_KEY")),
            coingecko_api_key=_clean(
                environ.get("COINGECKO_API_KEY")
                or environ.get("COINGECKO_PRO_API_KEY")
            ),
            openrouter_model=_clean(environ.get("OPENROUTER_MODEL"))
            or "openrouter/free",
            openrouter_base_url=_clean(environ.get("OPENROUTER_BASE_URL"))
            or "https://openrouter.ai/api/v1",
            coingecko_base_url=_clean(environ.get("COINGECKO_BASE_URL"))
            or "https://pro-api.coingecko.com/api/v3",
            openrouter_http_referer=_clean(environ.get("OPENROUTER_HTTP_REFERER")),
            openrouter_title=_clean(environ.get("OPENROUTER_TITLE")),
            request_timeout_seconds=timeout,
        )

    def require_openrouter_api_key(self) -> str:
        if not self.openrouter_api_key:
            raise ConfigurationError(
                "OPENROUTER_API_KEY is not set. Set it in the process "
                "environment or in a local .env file (see .env.example). "
                "Do not paste the key into chat."
            )
        return self.openrouter_api_key

    def require_coingecko_api_key(self) -> str:
        if not self.coingecko_api_key:
            raise ConfigurationError(
                "COINGECKO_API_KEY is not set. Obtain a CoinGecko Analyst "
                "key (for the hackathon: register on Superteam Earn and "
                "claim access), then set it in the process environment "
                "or in a local .env file (see .env.example). "
                "Do not paste the key into chat."
            )
        return self.coingecko_api_key

