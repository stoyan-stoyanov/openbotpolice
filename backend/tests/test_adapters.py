"""What every agent adapter must do, run for each registered agent on its synthetic session: a new
agent adds its session builder to SESSIONS. See docs/agent-adapters.md."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support import ScriptedModel, World, claude_turn, codex_turn

from sensor.agents import AGENTS
from sensor.transcripts import Context

# For each agent: where its session file goes, and one turn of it in the given folder: a request,
# an edit, a test run and its result, a message, and the end.
SESSIONS: dict[str, tuple[Callable[[World], Path], Callable[[str, str], list[dict[str, Any]]]]] = {
    "claude": (lambda w: w.claude_file(), claude_turn),
    "codex": (lambda w: w.codex_file(), codex_turn),
}


def test_every_agent_has_a_session_to_test_with():
    assert set(SESSIONS) == set(AGENTS)


@pytest.mark.parametrize("source", list(AGENTS))
def test_an_agent_says_who_it_is(source):
    agent = AGENTS[source]
    assert agent.id == source and agent.name and agent.tag
    assert isinstance(agent.home(), Path)


@pytest.mark.parametrize("source", list(AGENTS))
def test_a_turn_reads_as_events_in_order(source, tmp_path):
    _, turn = SESSIONS[source]
    lines = [json.dumps(record) for record in turn("/work/importer", "Skip bad rows")]
    ctx = Context()
    kinds = [event.kind for event in AGENTS[source].parse_lines(lines, ctx)]
    assert kinds[0] == "request" and kinds[-1] == "end"
    for kind in ("call", "result", "diff", "said"):
        assert kind in kinds, kinds
    assert ctx.cwd == "/work/importer"
    assert not ctx.turn_open
    # Reading backwards finds the same turn's start and end.
    marks = set().union(*(AGENTS[source].probe(line, ctx) for line in lines))
    assert {"added", "end"} <= marks


@pytest.mark.parametrize("source", list(AGENTS))
async def test_a_session_is_found_reviewed_once_and_not_again_after_a_restart(source, world):
    w = world()
    place, turn = SESSIONS[source]
    path = place(w)
    w.write(path, turn(w.project, "Skip bad rows"))
    await w.settle()
    [session] = w.engine.sessions()
    assert session["source"] == source and session["project"] == w.project
    [review] = w.model.seen
    assert "## Request\nSkip bad rows" in review and "+++ b/" in review

    model = ScriptedModel([])
    w.restart(model)
    await w.settle()
    assert model.seen == []
