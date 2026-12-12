"""Logging configuration with automatic secret redaction."""

from __future__ import annotations

import logging
import re
import sys
from typing import Iterable

_BEARER_RE = re.compile(r"(?i)\bBearer\s+[^\s,;]+")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(authorization|x-cg-pro-api-key|api[_-]?key)\b\s*[:=]\s*[^\s,;]+"
)


def _clean_secrets(secrets: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(secret for secret in secrets if secret)


def redact_secrets(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Replace configured secret values and credential-shaped patterns."""
    redacted = str(text)
    for secret in sorted(_clean_secrets(secrets), key=len, reverse=True):
        redacted = redacted.replace(secret, "***REDACTED***")
    redacted = _BEARER_RE.sub("Bearer ***REDACTED***", redacted)
    redacted = _SECRET_ASSIGNMENT_RE.sub(
        lambda match: f"{match.group(1)}=***REDACTED***", redacted
    )
    return redacted


class SecretRedactionFilter(logging.Filter):
    """Remove configured secret values and common credential patterns.

    Both the formatted log message and string arguments of an attached
    exception are redacted, so secrets cannot leak through either a
    normal message or a traceback.
    """

    def __init__(self, secrets: Iterable[str | None] = ()) -> None:
        super().__init__()
        self._secrets = _clean_secrets(secrets)

    def set_secrets(self, secrets: Iterable[str | None]) -> None:
        self._secrets = _clean_secrets(secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_secrets(record.getMessage(), self._secrets)
        record.args = ()
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            original_args = getattr(exc, "args", ())
            redacted_args = tuple(
                redact_secrets(arg, self._secrets) if isinstance(arg, str) else arg
                for arg in original_args
            )
            if redacted_args != original_args:
                try:
                    exc.args = redacted_args
                except Exception:
                    pass
        return True


class SecretRedactionFormatter(logging.Formatter):
    """Formatter that also redacts formatted exception tracebacks."""

    def __init__(
        self,
        fmt: str | None = None,
        secrets: Iterable[str | None] = (),
    ) -> None:
        super().__init__(fmt)
        self._secrets = _clean_secrets(secrets)

    def set_secrets(self, secrets: Iterable[str | None]) -> None:
        self._secrets = _clean_secrets(secrets)

    def formatException(self, exc_info):  # noqa: N802 - logging API name
        return redact_secrets(
            super().formatException(exc_info), self._secrets
        )


def configure_logging(
    level: int = logging.INFO, secrets: Iterable[str | None] = ()
) -> logging.Logger:
    """Configure root logging once.

    Repeated calls reuse the existing handler (no duplicates) and update
    its level and secret-redaction filter/formatter with the new values.
    """
    root = logging.getLogger()
    root.setLevel(level)
    clean_secrets = _clean_secrets(secrets)

    existing = None
    for handler in root.handlers:
        if getattr(handler, "_liquidity_sentinel_handler", False):
            existing = handler
            break

    if existing is not None:
        existing.setLevel(level)
        found_filter = False
        for filt in list(existing.filters):
            if isinstance(filt, SecretRedactionFilter):
                filt.set_secrets(clean_secrets)
                found_filter = True
        if not found_filter:
            existing.addFilter(SecretRedactionFilter(clean_secrets))
        if isinstance(existing.formatter, SecretRedactionFormatter):
            existing.formatter.set_secrets(clean_secrets)
        else:
            existing.setFormatter(
                SecretRedactionFormatter(
                    "%(asctime)s %(levelname)s %(name)s: %(message)s",
                    secrets=clean_secrets,
                )
            )
        return root

    handler = logging.StreamHandler(sys.stderr)
    handler._liquidity_sentinel_handler = True  # type: ignore[attr-defined]
    handler.setLevel(level)
    handler.setFormatter(
        SecretRedactionFormatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s",
            secrets=clean_secrets,
        )
    )
    handler.addFilter(SecretRedactionFilter(clean_secrets))
    root.addHandler(handler)
    return root


def redact_data(value, secrets=()):
    """Redact before JSON serialization so masking cannot corrupt JSON delimiters."""
    if isinstance(value, str):
        return redact_secrets(value, secrets)
    if isinstance(value, dict):
        return {redact_secrets(str(key), secrets): redact_data(item, secrets)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_data(item, secrets) for item in value]
    return value
