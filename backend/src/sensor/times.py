"""Times as Sensor keeps them: ISO 8601 in UTC in the database and the API, seconds in the engine."""

from __future__ import annotations

import time
from datetime import UTC, datetime


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def seconds(at: str) -> float | None:
    """An ISO time as seconds; None when it isn't one. A time without a zone is UTC."""
    try:
        value = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).timestamp()


def stamp(at: str) -> float:
    """An event's time as seconds; an unreadable one is now, so it counts as new."""
    value = seconds(at)
    return time.time() if value is None else value
