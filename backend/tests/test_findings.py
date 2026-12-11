"""Fewer, truer findings: low ones hidden unless asked for, and ones about code that's gone closed."""

from __future__ import annotations

import json
from uuid import uuid4

from support import Gateway, ScriptedModel

from sensor.engine import Engine
from sensor.findings import code_gone
from sensor.store import Store
from sensor.times import now_iso

DIFF = "@@ -1,3 +1,3 @@\n def load(lines):\n     rows = []\n-    return rows\n+    try:\n"


def finding(
    project, *, quote, severity="medium", category="bug", source="diff", path="importer.py", **fields
):
    now = now_iso()
    evidence = {"source": source, "path": path if source == "diff" else None, "line": 3, "quote": quote}
    if source == "diff":
        evidence["diff"] = DIFF
        # As Sensor records it: where the file was, whatever folder the session moves to.
        evidence["file"] = path if path.startswith("/") else f"{project}/{path}"
    return {
        "id": uuid4().hex,
        "session": "claude:s1",
        "source": "claude",
        "project": str(project),
        "key": uuid4().hex,
        "category": category,
        "severity": severity,
        "title": "A finding",
        "summary": "",
        "evidence": json.dumps(evidence),
        "request": "",
        "model": "m",
        "status": "open",
        "created_at": now,
        "updated_at": now,
        **fields,
    }


def parsed(row):
    return {**row, "evidence": json.loads(row["evidence"])}


def test_a_finding_about_code_that_is_gone_closes(tmp_path):
    project = tmp_path / "importer"
    project.mkdir()
    (project / "importer.py").write_text("def load(lines):\n    rows = []\n    try:\n")
    added = finding(project, quote=["try:"])
    removed = finding(project, quote=["return rows"])
    assert not code_gone(parsed(added))
    # The agent rewrote it: the line it was about isn't there any more.
    (project / "importer.py").write_text("def load(lines):\n    return [parse(line) for line in lines]\n")
    assert code_gone(parsed(added))
    # A quote of a line the change took out says nothing about what's there now.
    assert not code_gone(parsed(removed))
    # A deleted file is gone too; a session folder that's gone says nothing.
    (project / "importer.py").unlink()
    assert code_gone(parsed(added))
    assert not code_gone(parsed(finding(tmp_path / "gone", quote=["try:"])))
    # A finding from before Sensor kept the file can't tell a deleted file from a moved folder.
    older = parsed(finding(project, quote=["try:"]))
    del older["evidence"]["file"]
    assert not code_gone(older)
    # Nor do findings about commands, or actions only the user settles.
    assert not code_gone(parsed(finding(project, quote=["try:"], source="commands")))
    assert not code_gone(parsed(finding(project, quote=["try:"], category="out_of_scope")))


def test_the_engine_closes_them_and_hides_low_ones_unless_asked(tmp_path):
    project = tmp_path / "importer"
    project.mkdir()
    (project / "importer.py").write_text("def load(lines):\n    rows = []\n    try:\n")
    store = Store(tmp_path / "sensor.db")
    engine = Engine(store, Gateway(ScriptedModel([])), folders={})
    kept, gone, low = (
        finding(project, quote=["rows = []"]),
        finding(project, quote=["try:"], path=str(project / "other.py")),
        finding(project, quote=["try:"], severity="low"),
    )
    store.add_findings([kept, gone, low])
    store.touch_session(
        {
            "id": "claude:s1",
            "source": "claude",
            "project": str(project),
            "title": "Skip bad rows",
            "at": now_iso(),
            "working": 0,
            "branch": "main",
            "active": True,
        }
    )

    # Low ones are kept, but out of sight by default (min_severity="medium"): not listed, counted or notified.
    engine.settings()
    assert {f["id"] for f in store.findings(status="open")} == {kept["id"], gone["id"]}
    assert store.counts() == {"open": 2}
    assert [s["open"] for s in store.sessions("2000")] == [2]
    assert {f["id"] for f in store.new_findings("2000")} == {kept["id"], gone["id"]}
    # The reviewer still knows them all, so it doesn't report them again.
    assert len(store.findings(session="claude:s1", every=True)) == 3
    # Raising min_severity to "high" hides medium and low; lowering to "low" shows all three again.
    engine.save_settings({**engine.settings(), "min_severity": "high"})
    assert store.counts() == {}
    assert store.findings(status="open") == []
    assert store.new_findings("2000") == []
    assert len(store.findings(session="claude:s1", every=True)) == 3
    engine.save_settings({**engine.settings(), "min_severity": "low"})
    assert store.counts() == {"open": 3}

    # Legacy `show_low` settings migrate cleanly to `min_severity`.
    from sensor.settings import clean

    assert clean({"show_low": True}, ["claude"])["min_severity"] == "low"
    assert clean({"show_low": False}, ["claude"])["min_severity"] == "medium"
    assert "show_low" not in clean({"show_low": True}, ["claude"])

    # A fresh Engine hydrates store.min_severity from saved settings immediately on startup.
    engine.save_settings({**engine.settings(), "min_severity": "high"})
    restarted_store = Store(tmp_path / "sensor.db")
    Engine(restarted_store, Gateway(ScriptedModel([])), folders={})
    assert restarted_store.min_severity == "high"
    assert restarted_store.counts() == {}
    engine.save_settings({**engine.settings(), "min_severity": "low"})

    assert engine.retire_gone() == 1
    assert store.finding(gone["id"])["status"] == "resolved"
    assert store.finding(kept["id"])["status"] == "open"


def test_source_phrases_are_normalized_and_default_settings_drop_bugs():
    from sensor.findings import keep_finding
    from sensor.review import Evidence
    from sensor.settings import DEFAULTS

    evidence: Evidence = {
        "diffs": {"importer.py": DIFF},
        "roots": {"importer.py": "/work/importer"},
        "commands": "",
        "said": "Done. All tests pass.",
        "reasoning": "",
    }
    claim = {
        "category": "unsupported_claim",
        "severity": "medium",
        "title": "Claims tests pass without running them",
        "summary": "No tests ran.",
        "evidence": {
            "source": "message for the agent's last message",
            "path": None,
            "quote": ["Done. All tests pass."],
        },
    }
    kept = keep_finding(claim, DEFAULTS, evidence, "")
    assert kept is not None
    assert json.loads(kept["evidence"])["source"] == "message"

    # Under default alignment settings, bug findings are dropped unless Bugs is turned on.
    bug = {
        "category": "bug",
        "severity": "medium",
        "title": "Swallowed error",
        "summary": "Drops parse errors.",
        "evidence": {"source": "diff", "path": "importer.py", "quote": ["try:"]},
    }
    assert keep_finding(bug, DEFAULTS, evidence, "") is None
    assert (
        keep_finding(bug, {**DEFAULTS, "categories": [*DEFAULTS["categories"], "bug"]}, evidence, "")
        is not None
    )
