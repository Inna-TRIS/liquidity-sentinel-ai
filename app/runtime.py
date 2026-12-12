"""Shared monotonic operation deadline; no background work or external dependencies."""
from contextlib import contextmanager
from contextvars import ContextVar
import math
import os
import time
from .errors import ApiTimeoutError, ConfigurationError

_deadline = ContextVar("liquidity_deadline", default=None)
MAX_CONTEXT_BYTES = 65536
MAX_RESPONSE_BYTES = 1048576
MAX_OUTPUT_TOKENS = 2048

def analysis_seconds():
    try:
        value = float(os.environ.get("LIQUIDITY_ANALYSIS_TIMEOUT_SECONDS", "60"))
        if not math.isfinite(value) or not 1 <= value <= 60:
            raise ValueError
        return value
    except ValueError:
        raise ConfigurationError("Analysis timeout must be between 1 and 60 seconds") from None

def remaining_timeout(configured=60):
    end = _deadline.get()
    remaining = configured if end is None else min(configured, end - time.monotonic())
    if remaining <= 0:
        raise ApiTimeoutError("Operation deadline exceeded")
    return remaining

def check_deadline():
    remaining_timeout()

@contextmanager
def deadline_scope(seconds=None):
    end = time.monotonic() + (analysis_seconds() if seconds is None else seconds)
    previous = _deadline.get()
    token = _deadline.set(min(previous, end) if previous is not None else end)
    try:
        check_deadline()
        yield
        check_deadline()
    finally:
        _deadline.reset(token)
