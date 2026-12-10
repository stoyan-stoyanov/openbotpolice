"""Decoupled Alignment vs. experimental mid-turn BugFinder and shared-prefix KV cache reuse."""

from __future__ import annotations

import asyncio

from support import MISALIGNED_FINDING, SWALLOW_FINDING, claude_bash, claude_turn

import sensor.engine as engine_module
from sensor.review import CATEGORIES, SYSTEM, split_cache_prefix


async def test_alignment_and_bug_calls_share_exact_system_evidence_prefix_and_cache_key(world, monkeypatch):
    """On a mid-turn diff with Bugs enabled, Alignment runs first and warms the KV cache, then
    BugFinder runs on the byte-identical SystemMessage, evidence prefix, and session cache key."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    # Call 0 (Alignment) tries to sneak in a bug (dropped) + keeps MISALIGNED_FINDING;
    # Call 1 (BugFinder) tries to sneak in misalignment (dropped) + keeps SWALLOW_FINDING.
    w = world(
        [
            {"findings": [MISALIGNED_FINDING, SWALLOW_FINDING]},
            {"findings": [SWALLOW_FINDING, MISALIGNED_FINDING]},
        ]
    )
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES)})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()

    assert len(w.model.messages) == 2
    align_msgs, bug_msgs = w.model.messages
    assert align_msgs[0].content == SYSTEM
    assert bug_msgs[0].content == SYSTEM
    assert w.model.threads == ["sensor-claude:s1", "sensor-claude:s1"]

    align_split = split_cache_prefix(align_msgs[1].content)
    bug_split = split_cache_prefix(bug_msgs[1].content)
    assert align_split is not None and bug_split is not None
    # Byte-identical evidence prefix before `## Task` guarantees provider prefix cache reuse.
    assert align_split[0] == bug_split[0]
    assert "- misalignment:" in align_split[1] and "- bug:" not in align_split[1]
    assert "- bug:" in bug_split[1] and "- misalignment:" not in bug_split[1]

    # Each pass only records findings in its own scoped categories.
    assert sorted(f["category"] for f in w.store.findings()) == ["bug", "misalignment"]
    assert [row["found"] for row in w.store.reviews_since("")] == [1, 1]


def _parts(prompt: str) -> tuple[str, str]:
    split = split_cache_prefix(prompt)
    assert split is not None
    return split


async def test_bug_finder_never_runs_on_finished_turn_or_turn_end_timing(world):
    """Bug finding is strictly mid-turn: finished turns and `turn_end` mode run Alignment only."""
    w = world([{"findings": [MISALIGNED_FINDING]}, {"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES)})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert len(w.model.seen) == 1
    assert "- bug:" not in _parts(w.model.seen[0])[1]
    assert [f["category"] for f in w.store.findings()] == ["misalignment"]

    # `timing == "turn_end"` disables mid-turn bug finding completely.
    w.engine.save_settings({**w.engine.settings(), "timing": "turn_end"})
    w.write(w.claude_file(), claude_turn(w.project, "And log them", start=20))
    await w.settle()
    assert len(w.model.seen) == 2
    assert "- bug:" not in _parts(w.model.seen[1])[1]


async def test_bug_finder_skips_command_only_batches(world, monkeypatch):
    """A mid-turn batch with commands and no file diffs runs Alignment only, never BugFinder."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(engine_module, "COMMANDS_WAIT_SECONDS", 0.15)
    w = world([{"findings": []}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES)})
    turn = claude_turn(w.project, "Clean up the old exports")
    w.write(w.claude_file(), [*turn[:2], *claude_bash(w.project, "rm -rf ~/exports", "", start=1)])
    await w.settle()
    await asyncio.sleep(0.25)
    await w.settle()
    assert len(w.model.seen) == 1
    assert "- bug:" not in _parts(w.model.seen[0])[1]


async def test_bug_finder_failure_does_not_roll_back_alignment(world, monkeypatch):
    """Experimental BugFinder is failure-isolated: an error in the bug pass is logged without
    rolling back or retrying the Alignment pass that already succeeded."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([{"findings": [MISALIGNED_FINDING]}, RuntimeError("provider hiccup")])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES)})
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()

    assert [f["category"] for f in w.store.findings()] == ["misalignment"]
    assert "claude:s1" not in w.engine.errors
    assert not w.engine.streams[str(path)].pending
    with w.store.db() as db:
        rows = db.execute("SELECT found, error FROM reviews ORDER BY id").fetchall()
    assert len(rows) == 2
    assert rows[0]["found"] == 1 and rows[0]["error"] is None
    assert rows[1]["found"] == 0 and rows[1]["error"] and "provider hiccup" in rows[1]["error"]


async def test_bug_only_mode_runs_mid_turn_diffs_and_skips_turn_end(world, monkeypatch):
    """With only Bugs enabled (no alignment categories), mid-turn diffs run BugFinder and
    finished turns make zero model calls."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([{"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": ["bug"], "extra": ""})
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, turn[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.model.seen) == 1
    assert "- bug:" in _parts(w.model.seen[0])[1]
    assert [f["category"] for f in w.store.findings()] == ["bug"]

    # Turn end makes zero calls when only experimental Bugs is enabled.
    w.write(path, turn[7:])
    await w.settle()
    assert len(w.model.seen) == 1
