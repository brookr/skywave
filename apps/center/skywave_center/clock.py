"""One place for "now", so demo mode and tests can freeze time.

Set SKYWAVE_NOW to an ISO time (with offset) to freeze the clock, e.g. 2026-11-28T19:30:00-06:00.
"""
import os
from datetime import datetime, timezone


def now() -> datetime:
    fixed = os.environ.get("SKYWAVE_NOW")
    if fixed:
        return datetime.fromisoformat(fixed).astimezone(timezone.utc)
    return datetime.now(timezone.utc)
