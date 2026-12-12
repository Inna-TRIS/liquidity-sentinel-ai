"""Shared JSON HTTP transport used by the external API clients.

Only the Python standard library is used. Error messages contain an
endpoint label (a path, never a URL with credentials) and a status code,
never request headers or bodies.
"""

from __future__ import annotations

import json
import os
from .budget import reserve_attempt
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from ..errors import (
    ApiError,
    ApiTimeoutError,
    AuthenticationError,
    InvalidResponseError,
    NetworkError,
    RateLimitError,
)

Transport = Callable[[str, str, Mapping[str, str], bytes | None, float], tuple[int, bytes]]


class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):
        return None


def _open_request(request, timeout):
    if os.environ.get("LIQUIDITY_API_BUDGET_DB"):
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            NoRedirect(),
        )
        return opener.open(request, timeout=timeout)

    return urllib.request.urlopen(request, timeout=timeout)


def default_transport(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with _open_request(request, timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def _error_for_status(status: int, endpoint_label: str) -> ApiError:
    if status in (401, 403):
        return AuthenticationError("External API request failed", status_code=status, endpoint=endpoint_label)
    if status == 429:
        return RateLimitError("External API request failed", status_code=status, endpoint=endpoint_label)
    return ApiError("External API request failed", status_code=status, endpoint=endpoint_label)


def request_json(
    transport: Transport,
    method: str,
    url: str,
    headers: Mapping[str, str],
    *,
    payload: Any = None,
    timeout: float = 15.0,
    max_retries: int = 1,
    retry_delay_seconds: float = 0.5,
    endpoint_label: str = "external API",
) -> Any:
    """Perform one JSON request with a bounded number of retries."""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    attempts = max(0, int(max_retries)) + 1
    last_error: ApiError | None = None
    for attempt in range(attempts):
        if transport is default_transport:
            reserve_attempt(url)
        try:
            status, raw = transport(method, url, headers, body, timeout)
        except (TimeoutError, socket.timeout):
            last_error = ApiTimeoutError("External API request timed out", endpoint=endpoint_label)
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                last_error = ApiTimeoutError("External API request timed out", endpoint=endpoint_label)
            else:
                last_error = NetworkError("External API network error", endpoint=endpoint_label)
        except OSError:
            last_error = NetworkError("External API network error", endpoint=endpoint_label)
        else:
            text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            if 200 <= status < 300:
                if not text.strip():
                    return {}
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    raise InvalidResponseError(
                        "External API returned invalid JSON",
                        status_code=status,
                        endpoint=endpoint_label,
                    ) from None
            last_error = _error_for_status(status, endpoint_label)
        if attempt < attempts - 1 and last_error is not None and (last_error.retryable or isinstance(last_error, (ApiTimeoutError, NetworkError))):
            if retry_delay_seconds > 0:
                time.sleep(retry_delay_seconds)
            continue
        break
    assert last_error is not None
    raise last_error

