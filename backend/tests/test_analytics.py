"""What Sensor's reviews cost and found, as the Dashboard and Settings › Analytics show it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sensor.analytics import analytics
from sensor.store import Store


def review(at: datetime, session: str, model: str, **fields) -> dict:
    return {
        "session": session,
        "at": at.isoformat(),
        "model": model,
        "final": 1,
        "found": 0,
        "input_tokens": 100,
        "output_tokens": 10,
        "cost": None,
        "error": None,
        **fields,
    }


def finding(id: str, category: str, status: str, at: datetime, severity: str = "high") -> dict:
    return {
        "id": id,
        "session": "claude:s1",
        "source": "claude",
        "project": "/work/app",
        "key": id,
        "category": category,
        "severity": severity,
        "title": "t",
        "summary": "s",
        "evidence": json.dumps({"source": "diff", "quote": []}),
        "request": "",
        "model": "m",
        "status": status,
        "created_at": at.isoformat(),
        "updated_at": at.isoformat(),
    }


def test_analytics_sums_what_was_reported_and_leaves_the_rest_unknown(tmp_path):
    store = Store(tmp_path / "sensor.db")
    now = datetime.now(UTC)
    store.add_review(
        review(now, "claude:s1", "openrouter::a", cost=0.002, cached_tokens=40, reasoning_tokens=5, found=1)
    )
    # The ChatGPT sign-in gives no price and no cached figure: unknown, not zero.
    store.add_review(review(now, "codex:t1", "codex::b"))
    store.add_review(review(now - timedelta(days=3), "claude:s1", "openrouter::a", cost=0.001, error="boom"))
    store.add_review(review(now - timedelta(days=30), "claude:old", "openrouter::a", cost=5.0))
    store.add_findings(
        [
            finding("f1", "bug", "open", now),
            finding("f2", "bug", "resolved", now),
            finding("f3", "security", "ignored", now),
            finding("f4", "bug", "open", now - timedelta(days=30)),
            finding("f5", "unsupported_claim", "open", now, severity="low"),
        ]
    )

    week = analytics(store, 7)
    assert {k: week["totals"][k] for k in ("reviews", "failed", "sessions", "found")} == {
        "reviews": 3,
        "failed": 1,
        "sessions": 2,
        "found": 1,
    }
    assert week["totals"]["cost"] == {"value": 0.003, "known": 2}
    assert week["totals"]["cached_tokens"] == {"value": 40, "known": 1}
    assert week["totals"]["input_tokens"] == {"value": 300, "known": 3}
    assert week["today"]["reviews"] == 2 and len(week["daily"]) == 7 and week["daily"][-1]["reviews"] == 2
    assert {g["name"]: g["reviews"] for g in week["sources"]} == {"claude": 2, "codex": 1}
    assert {g["name"]: g["cost"]["value"] for g in week["models"]} == {
        "openrouter::a": 0.003,
        "codex::b": None,
    }
    # Default min_severity="medium" excludes the low finding from findings breakdown, while review totals stay exact.
    assert week["findings"] == [
        {"category": "bug", "open": 1, "resolved": 1, "ignored": 0},
        {"category": "security", "open": 0, "resolved": 0, "ignored": 1},
    ]
    store.min_severity = "low"
    assert analytics(store, 7)["findings"] == [
        {"category": "bug", "open": 1, "resolved": 1, "ignored": 0},
        {"category": "security", "open": 0, "resolved": 0, "ignored": 1},
        {"category": "unsupported_claim", "open": 1, "resolved": 0, "ignored": 0},
    ]
