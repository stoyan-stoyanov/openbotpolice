"""Desktop notifications for new findings."""

from __future__ import annotations

import json

from sensor.notifications import pending
from sensor.store import Store
from sensor.times import now_iso


def test_every_finding_of_a_big_review_is_notified(tmp_path):
    """One review can add more findings than one page of notifications, all at the same time."""
    store = Store(tmp_path / "s.db")
    cursor = pending(store, None)["cursor"]
    made = now_iso()
    store.add_findings(
        [
            {
                "id": f"f{n:02}",
                "session": "claude:s1",
                "source": "claude",
                "project": "/work/a",
                "key": f"k{n}",
                "category": "bug",
                "severity": "high",
                "title": f"Issue {n}",
                "summary": "",
                "evidence": json.dumps({"source": "commands", "quote": ["x"]}),
                "request": "",
                "model": "m",
                "status": "open",
                "created_at": made,
                "updated_at": made,
            }
            for n in range(25)
        ]
    )
    first = pending(store, cursor)
    second = pending(store, first["cursor"])
    assert first["items"] and second["items"], "the findings past the first page were never notified"
