"""Persistent limits for outbound API attempts."""

import os
import sqlite3
import time
from pathlib import Path

from contextlib import closing
from urllib.parse import urlsplit

from ..errors import ConfigurationError, RateLimitError
from ..runtime import remaining_timeout, check_deadline


def reserve_attempt(url, now=None):
    check_deadline()
    database = os.environ.get("LIQUIDITY_API_BUDGET_DB") or str(
        Path(__file__).resolve().parents[2] / "api_budget.sqlite3")

    target = urlsplit(url)

    providers = {
        "pro-api.coingecko.com": ("cg", 10, 200),
        "openrouter.ai": ("or", 3, 20),
    }

    if target.scheme != "https" or target.netloc not in providers:
        raise ConfigurationError("External API origin is not allowed")

    provider, default_minute, default_day = providers[target.netloc]

    prefix = "LIQUIDITY_" + provider.upper()

    try:
        minute_limit = int(os.environ.get(
            prefix + "_PER_MINUTE", str(default_minute)
        ))
        day_limit = int(os.environ.get(
            prefix + "_PER_DAY", str(default_day)
        ))

        if minute_limit < 1 or day_limit < 1:
            raise ValueError

    except ValueError:
        raise ConfigurationError("Invalid API budget settings") from None

    timestamp = int(time.time() if now is None else now)
    day = timestamp // 86400
    minute = timestamp // 60

    try:
        with closing(sqlite3.connect(database, timeout=remaining_timeout(5))) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")

                db.execute(
                    """CREATE TABLE IF NOT EXISTS api_budget (
                        provider TEXT PRIMARY KEY,
                        day INTEGER NOT NULL,
                        daily_count INTEGER NOT NULL,
                        minute INTEGER NOT NULL,
                        minute_count INTEGER NOT NULL
                    )"""
                )

                row = db.execute(
                    "SELECT day, daily_count, minute, minute_count "
                    "FROM api_budget WHERE provider = ?",
                    (provider,),
                ).fetchone()

                daily_count = 0
                minute_count = 0

                if row:
                    if row[0] == day:
                        daily_count = row[1]
                    if row[2] == minute:
                        minute_count = row[3]

                if daily_count >= day_limit or minute_count >= minute_limit:
                    raise RateLimitError(
                        "Local API budget exhausted",
                        status_code=429,
                        endpoint=provider,
                    )

                db.execute(
                    "INSERT OR REPLACE INTO api_budget "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        provider,
                        day,
                        daily_count + 1,
                        minute,
                        minute_count + 1,
                    ),
                )

    except (sqlite3.Error, OSError):
        check_deadline()
        raise ConfigurationError(
            "API budget database unavailable"
        ) from None
