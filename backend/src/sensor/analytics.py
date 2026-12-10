"""What Sensor's reviews cost and found, from what it recorded for each review.

A figure a provider didn't report stays unknown, with how many reviews it covers: a review with no
price is never counted as free.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from .store import Store

TOKENS = ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens")


def _metric(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    known = [row[key] for row in rows if row[key] is not None]
    return {"value": round(sum(known), 10) if known else None, "known": len(known)}


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "reviews": len(rows),
        "failed": sum(1 for row in rows if row["failed"]),
        "sessions": len({row["session"] for row in rows}),
        "found": sum(row["found"] for row in rows),
        **{key: _metric(rows, key) for key in (*TOKENS, "cost")},
    }


def _grouped(rows: list[dict[str, Any]], key) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return sorted(
        ({"name": name, **_totals(items)} for name, items in groups.items()),
        key=lambda group: -group["reviews"],
    )


def _day(at: str) -> str:
    """The local date a review ran on."""
    return datetime.fromisoformat(at).astimezone().date().isoformat()


def analytics(store: Store, days: int, now: datetime | None = None) -> dict[str, Any]:
    """Reviews, their usage and their findings over the last `days` days, today included."""
    today = (now or datetime.now()).astimezone().date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, datetime.min.time()).astimezone()
    rows = store.reviews_since(start.astimezone(UTC).isoformat())
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_day[_day(row["at"])].append(row)
    dates = [(first + timedelta(days=offset)).isoformat() for offset in range(days)]
    findings: dict[str, dict[str, int]] = defaultdict(lambda: {"open": 0, "resolved": 0, "ignored": 0})
    for item in store.findings_since(start.astimezone(UTC).isoformat()):
        findings[item["category"]][item["status"]] = item["n"]
    return {
        "days": days,
        "totals": _totals(rows),
        "today": _totals(by_day.get(today.isoformat(), [])),
        "daily": [{"date": date, **_totals(by_day.get(date, []))} for date in dates],
        "models": _grouped(rows, lambda row: row["model"]),
        "sources": _grouped(rows, lambda row: row["session"].split(":", 1)[0]),
        "findings": [{"category": category, **counts} for category, counts in sorted(findings.items())],
    }
