"""Steering: new findings reach the agent through its own hooks, within limits, and Sensor's hooks
go in and out of the user's hooks files without touching anything else."""

from __future__ import annotations

import asyncio
import json

import pytest
from support import (
    LOOSENED_FINDING,
    SWALLOW_FINDING,
    GatedModel,
    api,
    claude_blocked_stop,
    claude_final,
    claude_turn,
    codex_turn,
)

import sensor.engine as engine_module
from sensor import steer
from sensor.main import create_app
from sensor.review import CATEGORIES

LOW = {**SWALLOW_FINDING, "category": "security", "severity": "low", "title": "A log line was removed"}
CLAIMED = {**SWALLOW_FINDING, "category": "unsupported_claim", "title": "It says bad rows are logged"}
COUNTED = {
    **SWALLOW_FINDING,
    "title": "Nothing counts the rows that were skipped",
    "evidence": {"source": "diff", "path": "importer.py", "quote": ["try:"]},
}
USERS_OWN = {
    "model": "opus",
    "hooks": {
        "PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "./format.sh"}]}],
        "SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}],
    },
}


def test_turning_steering_on_and_off_changes_only_sensors_hooks(tmp_path):
    path, data = tmp_path / "settings.json", tmp_path / "data"
    path.write_text(json.dumps(USERS_OWN))
    steer.install(path, data, "claude")
    steer.install(path, data, "claude")  # Twice is once.
    config = json.loads(path.read_text())
    ours = steer.entries(data, "claude")
    assert config["hooks"]["PostToolUse"] == USERS_OWN["hooks"]["PostToolUse"] + ours["PostToolUse"]
    assert config["hooks"]["Stop"] == ours["Stop"] and config["model"] == "opus"
    assert steer.installed(path, data, "claude")
    # A stop may wait for a review; a tool call never does. An entry from before says so once
    # steering is turned on again.
    assert (
        ours["Stop"][0]["hooks"][0]["timeout"]
        > steer.STOP_WAIT
        > ours["PostToolUse"][0]["hooks"][0]["timeout"]
    )
    config["hooks"]["Stop"][0]["hooks"][0]["timeout"] = 5
    path.write_text(json.dumps(config))
    steer.install(path, data, "claude")
    assert json.loads(path.read_text())["hooks"]["Stop"] == ours["Stop"]

    steer.remove(path, data, "claude")
    assert json.loads(path.read_text()) == USERS_OWN

    # A file Sensor can't read is left as it is.
    path.write_text("{ not json")
    with pytest.raises(ValueError):
        steer.install(path, data, "claude")
    assert path.read_text() == "{ not json"


async def test_findings_reach_the_agent_once_while_its_turn_goes_on(world, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    # Alignment returns LOW; experimental mid-turn BugFinder returns SWALLOW_FINDING.
    w = world([{"findings": [LOW]}, {"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, turn[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    # Both kept; the low one is out of sight by default, and never steers.
    assert len(w.store.findings(every=True)) == 2

    after_tool = w.engine.hook_findings("claude", {"hook_event_name": "PostToolUse", "session_id": "s1"})
    context = after_tool["hookSpecificOutput"]["additionalContext"]
    assert context.startswith("Open Bot Police, the second model reviewing this session")
    assert "Every parse error is silently dropped" in context and "A log line was removed" not in context
    # Sent once: neither the next tool call nor the stop gets it again.
    assert w.engine.hook_findings("claude", {"hook_event_name": "PostToolUse", "session_id": "s1"}) is None
    assert w.engine.hook_findings("claude", {"hook_event_name": "Stop", "session_id": "s1"}) is None

    # The next turn doesn't get what an earlier one found.
    w.write(path, turn[7:] + claude_turn(w.project, "And log them", start=30)[:1])
    await w.settle()
    with w.store.db() as db:
        db.execute("UPDATE findings SET steered = NULL")
    assert w.engine.hook_findings("claude", {"hook_event_name": "Stop", "session_id": "s1"}) is None

    # Off, nothing is passed on.
    w.engine.save_settings({**w.engine.settings(), "steer": False})
    assert w.engine.hook_findings("claude", {"hook_event_name": "PostToolUse", "session_id": "s1"}) is None


async def test_steering_respects_min_severity_and_never_steers_low(world, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    medium = {**CLAIMED, "severity": "medium"}
    w = world([{"findings": [LOW, medium]}])
    w.engine.save_settings({**w.engine.settings(), "steer": True, "min_severity": "high"})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    # With min_severity="high", neither medium nor low steers.
    assert w.engine.hook_findings("claude", {"hook_event_name": "PostToolUse", "session_id": "s1"}) is None
    # Lowering to "low" steers medium, and still never steers low.
    w.engine.save_settings({**w.engine.settings(), "min_severity": "low"})
    note = w.engine.hook_findings("claude", {"hook_event_name": "PostToolUse", "session_id": "s1"})
    context = note["hookSpecificOutput"]["additionalContext"]
    assert "It says bad rows are logged" in context and "A log line was removed" not in context


def bugs(w) -> list[tuple[bool, bool]]:
    """Each bug finding: whether it went to the agent, and whether its review began after a stop."""
    with w.store.db() as db:
        rows = db.execute("SELECT steered, late FROM findings WHERE category = 'bug' ORDER BY created_at")
        return [(row["steered"] is not None, bool(row["late"])) for row in rows.fetchall()]


async def test_a_stop_is_held_for_a_bug_a_review_found_while_the_agent_worked(world, monkeypatch):
    """What a review of work in progress found and no tool call carried goes to the agent at its
    stop, a bug like any other."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([{"findings": [CLAIMED]}, {"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-60)[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    held = await w.engine.hook("claude", stop)
    assert held["decision"] == "block"
    assert "It says bad rows are logged" in held["reason"] and "silently dropped" in held["reason"]
    assert bugs(w) == [(True, False)]
    # Sent once.
    assert w.engine.hook_findings("claude", stop) is None


async def test_no_review_begun_once_the_agent_stopped_sends_it_back_for_a_bug(world, monkeypatch):
    """At the turn's end, only Alignment runs (zero bug-finder calls start). What the agent did
    against the request still reaches it. The next turn starts over and finds bugs mid-turn."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    # Turn 1 (finished): only 1 call (Alignment -> CLAIMED). Turn 2 (mid-turn): Alignment -> [], Bug -> COUNTED.
    w = world([{"findings": [CLAIMED]}, {"findings": []}, {"findings": [COUNTED]}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    path = w.claude_file()
    # The whole turn at once: nothing of it was reviewed before its end.
    w.write(path, claude_turn(w.project, "Skip bad rows", start=-60))
    await w.settle()
    assert len(w.model.seen) == 1 and bugs(w) == []

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    after_tool = {"hook_event_name": "PostToolUse", "session_id": "s1"}
    held = await w.engine.hook("claude", stop)
    assert held["decision"] == "block"
    assert "It says bad rows are logged" in held["reason"] and "silently dropped" not in held["reason"]
    # Sent back for the claim, it works on: nothing else waits.
    assert w.engine.hook_findings("claude", after_tool) is None
    assert w.engine.hook_findings("claude", stop) is None and bugs(w) == []

    # The next turn: a bug found while the agent works reaches it again.
    w.write(path, claude_turn(w.project, "And count them", start=-20)[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    note = w.engine.hook_findings("claude", after_tool)["hookSpecificOutput"]["additionalContext"]
    assert "Nothing counts the rows" in note


async def test_a_review_that_begins_between_the_stop_and_the_turns_end_is_late_too(world, monkeypatch):
    """The stop came before the agent's last work was reviewed: the review that then begins is of
    a stopped agent's work, so only Alignment runs and no bug review starts."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([{"findings": []}, {"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-60)[:7])
    await w.engine.poll()
    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    assert await w.engine.hook("claude", stop) is None
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.model.seen) == 1 and bugs(w) == []
    assert w.engine.hook_findings("claude", stop) is None


async def test_a_stop_waits_for_the_review_running_when_it_comes(world, monkeypatch):
    """A review that began while the agent worked is still running at the stop: the stop waits
    for both Alignment and experimental BugFinder, and the bug it finds goes to the agent."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    model = GatedModel([{"findings": []}, {"findings": [SWALLOW_FINDING]}])
    w = world(model=model)
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-60)[:7])
    await w.engine.poll()
    await asyncio.sleep(0.1)
    assert w.engine.reviewing() and not w.store.findings()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    waiting = asyncio.create_task(w.engine.hook("claude", stop))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    model.gate.set()
    held = await waiting
    assert held["decision"] == "block" and "silently dropped" in held["reason"]
    assert bugs(w) == [(True, False)]


async def test_a_stop_waits_only_so_long_and_the_review_goes_on(world, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(steer, "STOP_WAIT", 0.05)
    model = GatedModel([{"findings": []}, {"findings": [SWALLOW_FINDING]}])
    w = world(model=model)
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-60)[:7])
    await w.engine.poll()
    await asyncio.sleep(0.1)

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    assert await w.engine.hook("claude", stop) is None and w.engine.reviewing()
    model.gate.set()
    await w.settle()
    # Found by a review that began while the agent worked, too late for this stop.
    assert bugs(w) == [(False, False)]


async def test_while_a_stop_waits_the_turns_end_isnt_read_and_a_held_stop_isnt_one(world, monkeypatch):
    """The agent's last message is in its file before its Stop hook is answered. While the stop
    waits for a review, Sensor reads nothing more of the session and begins no review of it, so a
    stop it then holds is never judged as the turn's end; the real end is, once."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    model = GatedModel([{"findings": [CLAIMED]}])
    w = world(model=model)
    w.engine.save_settings({**w.engine.settings(), "steer": True})
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows", start=-60)
    w.write(path, turn[:7])
    await w.engine.poll()
    await asyncio.sleep(0.1)
    assert w.engine.reviewing()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    waiting = asyncio.create_task(w.engine.hook("claude", stop))
    await asyncio.sleep(0.02)
    w.write(path, turn[7:-1])
    await w.engine.poll()
    stream = w.engine.streams[str(path)]
    assert not any(event.kind == "end" for event in stream.pending)
    model.gate.set()
    assert (await waiting)["decision"] == "block"

    w.write(path, claude_blocked_stop(w.project, "Sensor flagged: it says bad rows are logged", start=-24))
    await w.settle()
    assert stream.ctx.turn_open and len(model.seen) == 1
    w.write(path, claude_final(w.project, "Bad rows are skipped one by one now.", start=-20))
    await w.settle()
    assert ["Turn status: finished" in prompt for prompt in model.seen] == [False, True]


async def test_an_end_read_before_the_stop_was_held_is_taken_back(world, monkeypatch):
    """The turn's last message was read before its Stop hook came, while a review ran: the review
    of the turn's end waits for the stop's answer, and a stop that is held has none."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    model = GatedModel([{"findings": [CLAIMED]}])
    w = world(model=model)
    w.engine.save_settings({**w.engine.settings(), "steer": True})
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows", start=-60)
    w.write(path, turn[:7])
    await w.engine.poll()
    await asyncio.sleep(0.1)
    w.write(path, turn[7:-1])
    await w.engine.poll()
    stream = w.engine.streams[str(path)]
    assert stream.pending[-1].kind == "end" and w.engine.reviewing()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    waiting = asyncio.create_task(w.engine.hook("claude", stop))
    await asyncio.sleep(0.02)
    model.gate.set()
    assert (await waiting)["decision"] == "block"
    # The review that ran is done, and none of the turn's end began: the end was taken back,
    # and the message stays, to be judged at the real end.
    assert len(model.seen) == 1 and not w.engine.reviewing()
    assert [event.kind for event in stream.pending] == ["reasoning", "said"]

    w.write(path, claude_blocked_stop(w.project, "Sensor flagged: every parse error is dropped", start=-24))
    w.write(path, claude_final(w.project, "Bad rows are skipped one by one now.", start=-20))
    await w.settle()
    assert ["Turn status: finished" in prompt for prompt in model.seen] == [False, True]


async def test_a_stop_that_isnt_held_lets_the_end_be_reviewed(world, monkeypatch):
    """What waited for the stop's answer goes on once it is given."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    model = GatedModel([{"findings": []}])
    w = world(model=model)
    w.engine.save_settings({**w.engine.settings(), "steer": True})
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows", start=-60)
    w.write(path, turn[:7])
    await w.engine.poll()
    await asyncio.sleep(0.1)
    w.write(path, turn[7:-1])
    await w.engine.poll()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    waiting = asyncio.create_task(w.engine.hook("claude", stop))
    await asyncio.sleep(0.02)
    model.gate.set()
    assert await waiting is None
    await w.settle()
    assert ["Turn status: finished" in prompt for prompt in model.seen] == [False, True]


# Findings are one when they quote the same lines: these quote a line each.
EVIDENCE = SWALLOW_FINDING["evidence"]
LINES = [
    "try:",
    "for line in lines:",
    "rows.append(parse(line))",
    "except ValueError:",
    "pass",
    "return rows",
    "rows = []",
]


def steered(w) -> int:
    with w.store.db() as db:
        return db.execute("SELECT COUNT(*) FROM findings WHERE steered IS NOT NULL").fetchone()[0]


async def test_a_note_holds_three_findings_and_the_next_tool_call_gets_the_rest(world, monkeypatch):
    """A long turn isn't out of notes after its first three findings: each tool call gets up to
    three more, until the turn's ceiling."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(steer, "STEERS_PER_TURN", 5)
    bugs = [
        {
            **SWALLOW_FINDING,
            "title": f"Bad rows are lost at {quote}",
            "evidence": {**EVIDENCE, "quote": [quote]},
        }
        for quote in LINES
    ]
    w = world([{"findings": []}, {"findings": bugs}])
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.store.findings()) == 7

    after_tool = {"hook_event_name": "PostToolUse", "session_id": "s1"}
    first = w.engine.hook_findings("claude", after_tool)["hookSpecificOutput"]["additionalContext"]
    assert first.count("Open Bot Police flagged:") == 3 and steered(w) == 3
    second = w.engine.hook_findings("claude", after_tool)["hookSpecificOutput"]["additionalContext"]
    assert second.count("Open Bot Police flagged:") == 2 and steered(w) == 5
    # The ceiling: the rest wait for the user.
    assert w.engine.hook_findings("claude", after_tool) is None and steered(w) == 5


async def test_a_turns_stops_are_held_for_three_findings_in_all(world, monkeypatch):
    """However many notes a turn may get while the agent works, its stops are held for three
    findings and no more: the fourth waits for the user."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    claims = [
        {**CLAIMED, "title": f"It says {quote} is tested", "evidence": {**EVIDENCE, "quote": [quote]}}
        for quote in LINES[:4]
    ]
    w = world([{"findings": claims}])
    w.engine.save_settings({**w.engine.settings(), "steer": True})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    held = w.engine.hook_findings("claude", stop)
    assert held["decision"] == "block" and held["reason"].count("Open Bot Police flagged:") == 3
    assert w.engine.hook_findings("claude", stop) is None and steered(w) == 3


async def test_a_stop_is_held_for_a_finding_and_the_hook_needs_its_own_token(world, tmp_path, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    home = tmp_path / "claude-home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    w = world([{"findings": [CLAIMED]}])
    app = create_app(
        tmp_path / "api-data", watch=False, port=8123, folders={"claude": w.claude, "codex": w.codex}
    )
    services = app.state.services
    services.engine.models = w.engine.models
    services.engine.save_settings(
        {**services.engine.settings(), "onboarded": True, "model": w.engine.settings()["model"]}
    )
    token = (tmp_path / "api-data" / "hook.env").read_text().split("SENSOR_HOOK_TOKEN=")[1].strip()
    async with api(app) as client:
        state = (await client.put("/api/steer", json={"enabled": True})).json()
        assert state["enabled"] and state["tools"][0] == {
            **state["tools"][0],
            "tool": "claude",
            "installed": True,
        }
        assert "hook.sh' claude" in (home / "settings.json").read_text()

        w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
        await services.engine.poll()
        await asyncio.sleep(0.1)
        await services.engine.poll()
        await asyncio.gather(*services.engine.reviews.values())
        body = {"hook_event_name": "Stop", "session_id": "s1", "stop_hook_active": False}
        assert (await client.post("/api/hooks/claude", json=body)).status_code == 401
        held = await client.post("/api/hooks/claude", json=body, headers={"X-Sensor-Hook": token})
        assert held.json()["decision"] == "block" and "Open Bot Police flagged" in held.json()["reason"]
        assert (
            await client.post("/api/hooks/claude", json=body, headers={"X-Sensor-Hook": token})
        ).status_code == 204

        assert not (await client.put("/api/steer", json={"enabled": False})).json()["enabled"]
        assert not (home / "settings.json").exists() or "hook.sh" not in (home / "settings.json").read_text()


async def test_codex_steering_needs_its_own_consent_and_leaves_other_hooks_intact(
    world, tmp_path, monkeypatch
):
    w = world([])
    monkeypatch.setenv("CODEX_HOME", str(w.codex.parent))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(w.claude.parent))
    path = w.codex.parent / "hooks.json"
    path.write_text(json.dumps(USERS_OWN))
    path.chmod(0o600)
    existing = path.read_bytes()
    data = tmp_path / "app data"
    app = create_app(data, watch=False, port=8123, folders={"claude": w.claude, "codex": w.codex})
    engine = app.state.services.engine
    async with api(app) as client:
        # A pre-upgrade client can only enable the original agent.
        state = (await client.put("/api/steer", json={"enabled": True})).json()
        assert path.read_bytes() == existing
        tools = {tool["tool"]: tool for tool in state["tools"]}
        assert tools["claude"]["enabled"] and not tools["codex"]["enabled"]
        assert "/hooks" in tools["codex"]["approval"]
        assert tools["codex"]["file"] == str(path)
        other = w.claude.parent / "settings.json"
        saved = other.read_bytes()
        enable = {"tool": "codex", "enabled": True}
        for _ in range(2):
            response = await client.put("/api/steer", json=enable)
            assert response.status_code == 200
        ours = json.loads(tools["codex"]["adds"])["hooks"]
        hooks = json.loads(path.read_text())["hooks"]
        assert hooks["PostToolUse"] == USERS_OWN["hooks"]["PostToolUse"] + ours["PostToolUse"]
        assert hooks["Stop"] == ours["Stop"]
        assert path.stat().st_mode & 0o777 == 0o600
        assert other.read_bytes() == saved
        # Saving a general preference can't grant or remove Steering consent.
        assert (await client.put("/api/settings", json={"steer_sources": []})).status_code == 200
        assert engine.settings()["steer_sources"] == ["claude", "codex"]
        assert (await client.put("/api/steer", json={**enable, "tool": "other"})).status_code == 422
        await client.put("/api/steer", json={"tool": "codex", "enabled": False})
        assert engine.settings()["steer_sources"] == ["claude"]
        assert json.loads(path.read_text()) == USERS_OWN
        assert other.read_bytes() == saved
        for malformed in ("{", '{"hooks":{"Stop":{}}}'):
            path.write_text(malformed)
            assert (await client.put("/api/steer", json=enable)).status_code == 409
            assert path.read_text() == malformed
            assert engine.settings()["steer_sources"] == ["claude"]
            assert other.read_bytes() == saved


@pytest.mark.parametrize("event", ["PostToolUse", "Stop"])
async def test_codex_only_steers_the_watched_session_once(world, tmp_path, monkeypatch, event):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    w = world([{"findings": [LOOSENED_FINDING]}])
    app = create_app(
        tmp_path / "api-data", watch=False, port=8123, folders={"claude": w.claude, "codex": w.codex}
    )
    services = app.state.services
    engine = services.engine
    engine.models = w.engine.models
    # Simulate upgrading a database with Steering on before per-agent settings.
    engine.save_settings({**w.engine.settings(), "steer": True})
    path = w.codex_file()
    records = codex_turn(w.project, "Fix the failing eval", start=-1)
    w.write(path, records)
    original = path.read_bytes()
    await engine.poll()
    await asyncio.gather(*engine.reviews.values())
    assert len(services.store.findings()) == 1
    body = {"session_id": records[0]["payload"]["id"], "hook_event_name": event, "turn_id": "u"}
    headers = {"X-Sensor-Hook": services.hook_token}
    url = "/api/hooks/codex"
    async with api(app) as client:
        assert (await client.post(url, json=body, headers=headers)).status_code == 204
        assert (await client.put("/api/steer", json={"tool": "codex", "enabled": True})).status_code == 200
        assert (await client.post(url, json=body)).status_code == 401
        stale = await client.post(url, json={**body, "turn_id": "next"}, headers=headers)
        assert stale.status_code == 204
        assert (
            await client.post(url, json={**body, "session_id": "other"}, headers=headers)
        ).status_code == 204
        assert (
            await client.post(url, json={**body, "hook_event_name": "Other"}, headers=headers)
        ).status_code == 204
        engine.set_watched([w.project], False)
        assert (await client.post(url, json=body, headers=headers)).status_code == 204
        engine.set_watched([w.project], True)
        engine.save_settings({**engine.settings(), "sources": ["claude"]})
        assert (await client.post(url, json=body, headers=headers)).status_code == 204
        engine.save_settings({**engine.settings(), "sources": ["codex"]})
        result = (await client.post(url, json=body, headers=headers)).json()
        if event == "Stop":
            assert result["decision"] == "block"
            text = result["reason"]
        else:
            assert result["hookSpecificOutput"]["hookEventName"] == event
            text = result["hookSpecificOutput"]["additionalContext"]
        assert LOOSENED_FINDING["title"] in text and "tests/test_eval.py" in text
        assert (await client.post(url, json=body, headers=headers)).status_code == 204
        tools = (await client.get("/api/steer")).json()["tools"]
        assert next(t for t in tools if t["tool"] == "codex")["received"] == [event]
        assert path.read_bytes() == original
