"""Shared JSON HTTP transport used by the external API clients.

Only the Python standard library is used. Error messages contain an
endpoint label (a path, never a URL with credentials) and a status code,
never request headers or bodies.
"""

from __future__ import annotations

import json
from .budget import reserve_attempt
from ..runtime import deadline_scope, remaining_timeout, check_deadline, MAX_RESPONSE_BYTES
from urllib.parse import urlsplit
import socket
import threading
import http.client
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from ..errors import (
    ApiError,
    ConfigurationError,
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
    sockets = []
    expired = threading.Event()

    class DeadlineConnection(http.client.HTTPSConnection):
        def connect(self):
            http.client.HTTPConnection.connect(self)
            sockets.append(self.sock)
            self.sock.settimeout(remaining_timeout(timeout))
            hostname = self._tunnel_host or self.host
            self.sock = self._context.wrap_socket(self.sock, server_hostname=hostname,
                                                  do_handshake_on_connect=False)
            sockets.append(self.sock)
            if expired.is_set():
                self.close()
                raise TimeoutError("Operation deadline exceeded")
            self.sock.do_handshake()
            check_deadline()

    class DeadlineHTTPS(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(DeadlineConnection, req, context=self._context)

    def abort():
        expired.set()
        for connection in sockets:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    timer = threading.Timer(remaining_timeout(timeout), abort)
    timer.daemon = True
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), DeadlineHTTPS())
    timer.start()
    try:
        response = opener.open(request, timeout=remaining_timeout(timeout))
        response._liquidity_timer = timer
        return response
    except urllib.error.HTTPError as exc:
        exc._liquidity_timer = timer
        raise
    except BaseException:
        timer.cancel()
        timer.join()
        raise


def _read_bounded(response, timeout):
    declared = response.headers.get("Content-Length")
    if declared is not None:
        try:
            if int(declared) < 0 or int(declared) > MAX_RESPONSE_BYTES:
                raise InvalidResponseError("External response size limit exceeded")
        except ValueError:
            raise InvalidResponseError("Invalid external Content-Length") from None
    chunks = []
    total = 0
    while True:
        left = remaining_timeout(timeout)
        # Refresh the socket timeout before each read; read1 performs at most one raw read.
        raw_socket = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
        if raw_socket is not None:
            raw_socket.settimeout(left)
        reader = getattr(response, "read1", response.read)
        chunk = reader(min(65536, MAX_RESPONSE_BYTES + 1 - total))
        check_deadline()
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise InvalidResponseError("External response size limit exceeded")
        chunks.append(chunk)


def default_transport(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc not in ("openrouter.ai", "pro-api.coingecko.com"):
        raise ConfigurationError("External API origin is not allowed")
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with _open_request(request, timeout) as response:
            try:
                return int(response.status), _read_bounded(response, timeout)
            finally:
                response._liquidity_timer.cancel()
                response._liquidity_timer.join()
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                return int(exc.code), _read_bounded(exc, timeout)
            finally:
                exc._liquidity_timer.cancel()
                exc._liquidity_timer.join()


def _error_for_status(status: int, endpoint_label: str) -> ApiError:
    if status in (401, 403):
        return AuthenticationError("External API request failed", status_code=status, endpoint=endpoint_label)
    if status == 429:
        return RateLimitError("External API request failed", status_code=status, endpoint=endpoint_label)
    return ApiError("External API request failed", status_code=status, endpoint=endpoint_label)


def _request_json(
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
    body = None if payload is None else json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    attempts = 1 if method.upper() == "POST" else min(2, max(0, int(max_retries)) + 1)
    last_error: ApiError | None = None
    for attempt in range(attempts):
        check_deadline()
        if transport is default_transport:
            reserve_attempt(url)
        try:
            status, raw = transport(method, url, headers, body, remaining_timeout(timeout))
            check_deadline()
            if len(raw) > MAX_RESPONSE_BYTES:
                raise InvalidResponseError("External response size limit exceeded", endpoint=endpoint_label)
        except (TimeoutError, socket.timeout):
            check_deadline()
            last_error = ApiTimeoutError("External API request timed out", endpoint=endpoint_label)
        except urllib.error.URLError as exc:
            check_deadline()
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                last_error = ApiTimeoutError("External API request timed out", endpoint=endpoint_label)
            else:
                last_error = NetworkError("External API network error", endpoint=endpoint_label)
        except OSError:
            check_deadline()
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
                time.sleep(min(retry_delay_seconds, remaining_timeout()))
                check_deadline()
            continue
        break
    assert last_error is not None
    raise last_error



def request_json(transport, method, url, headers, **kwargs):
    with deadline_scope(kwargs.get("timeout", 15.0)):
        return _request_json(transport, method, url, headers, **kwargs)
