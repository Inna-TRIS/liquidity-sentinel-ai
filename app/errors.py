"""Shared exceptions. Error messages must never contain secret values."""

from __future__ import annotations


class LiquiditySentinelError(Exception):
    """Base class for expected application errors."""


class ConfigurationError(LiquiditySentinelError):
    """A required setting or environment variable is missing/invalid."""


class ApiError(LiquiditySentinelError):
    """An external API call failed."""

    def __init__(self, message: str, *, status_code: int | None = None, endpoint: str | None = None) -> None:
        self.status_code = status_code
        self.endpoint = endpoint
        details = []
        if status_code is not None:
            details.append(f"status={status_code}")
        if endpoint:
            details.append(f"endpoint={endpoint}")
        suffix = f" ({chr(44).join(details)})" if details else ""
        super().__init__(f"{message}{suffix}")

    @property
    def retryable(self) -> bool:
        return self.status_code == 429 or (self.status_code is not None and self.status_code >= 500)


class AuthenticationError(ApiError):
    """The API rejected credentials (HTTP 401/403)."""


class RateLimitError(ApiError):
    """The API rate limit was exceeded (HTTP 429)."""


class ApiTimeoutError(ApiError):
    """The API did not respond within the configured timeout."""


class NetworkError(ApiError):
    """A network error prevented reaching the API."""


class InvalidResponseError(ApiError):
    """The API returned a malformed or unexpected response."""
