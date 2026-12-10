"""What Sensor watches: old history is context, and agents or projects turned off, temporary
folders and a paused Sensor send nothing to the model."""

from __future__ import annotations

import asyncio

from support import MISALIGNED_FINDING, claude_turn

from sensor import engine as engine_module
from sensor import folders


async def test_between_full_passes_only_recent_files_are_looked_at(world, monkeypatch):
    from sensor import engine as engine_module

    monkeypatch.setattr(engine_module, "SCAN_SECONDS", 3600.0)
    w = world()
    recent, old = w.claude_file("recent"), w.claude_file("old")
    w.write(recent, claude_turn(w.project, "Skip bad rows")[:1])
    w.write(old, claude_turn(w.project, "Rename the module")[:1], age=7200)
    await w.engine.poll()  # the first pass looks at every file
    looked: list[str] = []
    original = engine_module.restat
    monkeypatch.setattr(
        engine_module, "restat", lambda items: looked.extend(i.path for i in items) or original(items)
    )
    w.write(recent, claude_turn(w.project, "Skip bad rows", start=5)[1:2])
    await w.engine.poll()
    # The file written lately, read again; the one untouched for hours, left for the next full pass.
    assert looked == [str(recent)]
    assert w.engine.streams[str(recent)].offset == recent.stat().st_size
    # A change of settings looks at every file again on the next pass.
    w.engine.save_settings(w.engine.settings())
    w.write(old, claude_turn(w.project, "Rename the module", start=5)[1:2])
    await w.engine.poll()
    assert w.engine.streams[str(old)].offset == old.stat().st_size


async def test_work_pending_when_its_tool_is_turned_off_isnt_reviewed(world, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows")[:7])  # an edit and a test run, turn open
    await w.engine.poll()
    assert w.engine.streams[str(path)].pending
    w.engine.save_settings({**w.engine.settings(), "sources": ["codex"]})
    await asyncio.sleep(0.3)
    await w.settle()
    assert w.model.seen == []
    assert not w.engine.streams[str(path)].pending


async def test_a_session_written_while_its_tool_was_off_isnt_reviewed(world):
    w = world()
    w.engine.save_settings({**w.engine.settings(), "sources": ["codex"]})
    await w.engine.poll()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows", start=-60))  # a minute ago, while off
    await w.engine.poll()
    w.engine.save_settings({**w.engine.settings(), "sources": ["claude", "codex"]})
    await w.settle()
    assert w.model.seen == []
    # What it writes from now on is.
    w.write(path, claude_turn(w.project, "Now rename the module", start=5))
    await w.settle()
    assert len(w.model.seen) == 1


async def test_old_history_is_context_not_reviewed(world):
    """A session from before Sensor was watching isn't reviewed; when it continues, its earlier
    request is still what the new work is judged by."""
    w = world()
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows", start=-7200)
    w.write(path, turn[:5], age=7200)
    await w.settle()
    assert w.model.seen == []

    # It goes on now: a test run and the turn's end.
    w.write(path, claude_turn(w.project, "not read", start=0)[5:])
    await w.settle()
    [prompt] = w.model.seen
    assert "## Request\nSkip bad rows" in prompt
    # The old edit stays history.
    assert "except ValueError" not in prompt and "pytest -q tests/test_importer.py" in prompt


async def test_unwatched_projects_and_paused_sensor_send_nothing(world):
    w = world()
    w.store.set_setting(
        "sensor", {"onboarded": True, "model": {"provider": "openrouter", "model": "m"}, "watch_new": False}
    )
    w.engine._settings = None
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert w.model.seen == []
    assert w.store.projects()[0]["watched"] is False

    w.store.set_projects([w.project], True)
    w.engine.save_settings({**w.engine.settings(), "enabled": False})
    w.write(w.claude_file(), claude_turn(w.project, "Again", start=10))
    await w.settle()
    assert w.model.seen == []


async def test_a_project_in_a_temporary_folder_is_not_watched_until_turned_on(world, monkeypatch):
    w = world([{"findings": [MISALIGNED_FINDING]}])
    monkeypatch.setattr(folders, "TEMPORARY", (str(w.root) + "/",))
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert w.model.seen == [] and w.engine.sessions() == []
    assert w.store.projects()[0]["watched"] is False

    w.store.set_projects([w.project], True)
    w.write(path, claude_turn(w.project, "And log them", start=10))
    await w.settle()
    assert len(w.model.seen) == 1 and len(w.engine.sessions()) == 1
    assert w.store.counts() == {"open": 1}

    # Watched no more, its findings are out of sight too, until it's watched again.
    w.store.set_projects([w.project], False)
    assert w.store.counts() == {} and w.store.findings() == [] and w.engine.sessions() == []
