"""The checklist: what a turn's change meets in the project is listed, and each thing checked."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from support import IMPORTER, ScriptedModel, api, claude_bash, claude_final, claude_turn, repository

import sensor.engine as engine_module
from sensor import checklist, steer
from sensor.main import create_app
from sensor.providers.openai_chat import review_thread_id
from sensor.review import CATEGORIES, SYSTEM, split_cache_prefix

STRIPPED = {
    "category": "bug",
    "severity": "medium",
    "title": "A blank line is parsed as a row",
    "summary": "The user asked to strip each line. A line of spaces is now parsed as an empty row.",
    "evidence": {"source": "diff", "path": "importer.py", "quote": ["rows.append(parse(line.strip()))"]},
}


class Model(ScriptedModel):
    """Answers a review, a list and a check each in its own way, whatever order they come in,
    and keeps the lists or the checks waiting while their gate is closed."""

    def __init__(self, meets: list[str], checks: dict[str, Any] | None = None):
        super().__init__([])
        self.meets = meets
        # A check's reply, by a word of the thing it checks.
        self.checks = checks or {}
        self.kinds: list[str] = []
        self.gates = {"list": asyncio.Event(), "check": asyncio.Event()}
        for gate in self.gates.values():
            gate.set()

    async def ainvoke(self, messages, **limits):
        prompt = messages[-1].content
        self.messages.append(list(messages))
        self.threads.append(review_thread_id())
        split = split_cache_prefix(prompt)
        suffix = split[1] if split else prompt
        kind = (
            "list"
            if "List what the changed code meets" in prompt
            else "check"
            if "## Check one thing" in prompt
            else "bug"
            if "- bug:" in suffix
            else "alignment"
        )
        self.seen.append(prompt)
        self.kinds.append(kind)
        reply: dict[str, Any] = {"findings": []}
        if kind == "list":
            reply = {"meets": [{"what": what, "names": []} for what in self.meets]}
        elif kind == "check":
            asked = prompt.rsplit("report nothing else: ", 1)[1]
            found = next((reply for word, reply in self.checks.items() if word in asked), [])
            reply = {"walk": "an input, walked through", "findings": found, "fixed": []}
        if kind in self.gates:
            await self.gates[kind].wait()
        return AIMessage(
            content=json.dumps(reply),
            usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
        )

    def of(self, kind: str) -> list[str]:
        return [prompt for prompt, its in zip(self.seen, self.kinds, strict=True) if its == kind]


def rewrite(project: Path, old: str, new: str) -> None:
    file = project / "importer.py"
    file.write_text(file.read_text().replace(old, new))


def command(w, text: str, *, start: float, call: str) -> list[dict]:
    return claude_bash(w.project, f"python rewrite.py importer.py {text}", "", start=start, call=call)


async def begun(
    w, model: Model, monkeypatch, *, steering: bool = False, settled: float = 0.0, bugs: bool = True
) -> Path:
    """A turn under way in a git project, its first change made by a command and reviewed."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(checklist, "SETTLED_SECONDS", settled)
    monkeypatch.setattr(checklist, "LOOK_SECONDS", 0.02)
    categories = list(CATEGORIES) if bugs else [c for c in CATEGORIES if c != "bug"]
    w.engine.save_settings(
        {**w.engine.settings(), "categories": categories, "checklist": True, "steer": steering}
    )
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Strip each line before parsing")[:2])
    await w.settle()
    rewrite(project, "parse(line)", "parse(line.strip())")
    w.write(path, command(w, "strip", start=1, call="toolu_bash03"))
    await reviewed(w)
    return path


async def reviewed(w) -> None:
    """The reviews that are due have run."""
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()


async def until(model: Model, kind: str, count: int = 1) -> None:
    """The model has been asked for so many lists or checks."""
    for _ in range(200):
        if model.kinds.count(kind) >= count:
            return
        await asyncio.sleep(0.01)


async def checked(w) -> None:
    """The reviews that are due have run, and the checklist has asked all it has to ask of the
    turn as it is: no call of it under way, and none begun over its worker's next looks."""
    await reviewed(w)
    calm, asked = 0, -1
    for _ in range(500):
        states = list(w.engine.checklists.values())
        asking = [task for s in states for task in (s.listing, s.checking) if task and not task.done()]
        if asking:
            await asyncio.gather(*asking, return_exceptions=True)
        calm = calm + 1 if not asking and len(w.model.seen) == asked else 0
        asked = len(w.model.seen)
        if calm >= 10:
            return
        await asyncio.sleep(0.02)


async def test_the_checklist_is_off_unless_turned_on(world, monkeypatch):
    model = Model(["blank lines"])
    w = world(model=model)
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES)})
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Strip each line before parsing")[:2])
    await w.settle()
    rewrite(project, "parse(line)", "parse(line.strip())")
    w.write(path, command(w, "strip", start=1, call="toolu_bash03"))
    await checked(w)
    assert model.kinds == ["alignment", "bug"]


async def test_what_a_change_meets_is_listed_and_each_thing_checked(world, monkeypatch):
    model = Model(["blank lines: a line of spaces", "a line with a tab"], {"blank": [STRIPPED]})
    w = world(model=model)
    await begun(w, model, monkeypatch)
    await checked(w)

    assert model.kinds == ["alignment", "bug", "list", "check", "check"]
    # Every call (Alignment, Bug, List, Checks) shares the static system prompt and session cache key.
    assert all(msgs[0].content == SYSTEM for msgs in model.messages)
    assert set(model.threads) == {"sensor-claude:s1"}
    [listing] = model.of("list")
    assert "Turn status: in progress" in listing and "## Request\nStrip each line before parsing" in listing
    assert (
        "+        rows.append(parse(line.strip()))" in listing and "rewrite.py importer.py strip" in listing
    )
    first, second = model.of("check")
    assert "Check only this, and report nothing else: blank lines: a line of spaces" in first
    assert "report nothing else: a line with a tab" in second
    # Parallel checks share an identical cacheable evidence prefix before `## Task`.
    first_split, second_split = split_cache_prefix(first), split_cache_prefix(second)
    assert first_split is not None and second_split is not None
    assert first_split[0] == second_split[0]
    # A check is shown the change, not the turn's commands again.
    assert "+        rows.append(parse(line.strip()))" in first and "rewrite.py" not in first

    [finding] = w.store.findings()
    assert finding["title"] == STRIPPED["title"] and finding["evidence"]["path"] == "importer.py"
    assert not finding["late"] and finding["checked"] == "blank lines: a line of spaces"
    # Alignment, bug, list, and checks are all counted with the session's reviews.
    assert [row["found"] for row in w.store.reviews_since("")] == [0, 0, 0, 1]


async def test_only_the_first_things_listed_are_checked(world, monkeypatch):
    model = Model([f"thing {n}" for n in range(checklist.LISTED + 3)])
    w = world(model=model)
    await begun(w, model, monkeypatch)
    await checked(w)
    assert model.kinds.count("check") == checklist.CHECKED
    assert f"thing {checklist.CHECKED - 1}" in model.of("check")[-1]


async def test_later_checks_read_all_the_turn_changed_and_dont_wait_for_a_new_list(world, monkeypatch):
    """The turn changes the file again: the checks read the whole change so far against the list
    there is, at once, while a new list is made beside them for the checks after."""
    model = Model(["blank lines"])
    w = world(model=model)
    path = await begun(w, model, monkeypatch)
    await checked(w)
    assert model.kinds == ["alignment", "bug", "list", "check"]

    model.gates["list"].clear()
    rewrite(Path(w.project), "rows = []", "rows = list()")
    w.write(path, command(w, "list", start=3, call="toolu_bash04"))
    await reviewed(w)
    await until(model, "check", 2)
    await until(model, "list", 2)
    # Checked while the new list is still being made.
    assert sorted(model.kinds[4:]) == ["alignment", "bug", "check", "list"]
    again = model.of("check")[1]
    assert "+    rows = list()" in again and "+        rows.append(parse(line.strip()))" in again
    # The review between them read only what was new.
    assert "+        rows.append(parse(line.strip()))" not in model.of("alignment")[1]
    model.gates["list"].set()
    await checked(w)
    # The same change isn't listed or checked twice.
    assert model.kinds.count("check") == 2 and model.kinds.count("list") == 2


async def test_no_check_begins_once_the_agent_has_stopped(world, monkeypatch):
    """The turn ends while its first list is being made: the list is of no use to the agent any
    more, and nothing is checked."""
    model = Model(["blank lines"], {"blank": [STRIPPED]})
    model.gates["list"].clear()
    w = world(model=model)
    path = await begun(w, model, monkeypatch)
    await until(model, "list")
    assert model.kinds == ["alignment", "bug", "list"]

    w.write(path, claude_final(w.project, "Done.", start=5))
    await reviewed(w)
    model.gates["list"].set()
    await checked(w)
    assert "check" not in model.kinds and model.kinds.count("list") == 1
    assert not w.store.findings()


async def test_a_stop_waits_for_the_checks_that_run_and_hands_over_what_they_find(world, monkeypatch):
    model = Model(["blank lines", "tabs"], {"blank": [STRIPPED]})
    model.gates["check"].clear()
    w = world(model=model)
    await begun(w, model, monkeypatch, steering=True)
    await until(model, "check", 2)

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    waiting = asyncio.create_task(w.engine.hook("claude", stop))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    model.gates["check"].set()
    held = await waiting
    assert held["decision"] == "block" and "blank line is parsed" in held["reason"]
    await checked(w)


async def test_a_stop_doesnt_wait_for_a_list(world, monkeypatch):
    """A list still being made when the agent stops leads to no check: the stop isn't held."""
    monkeypatch.setattr(steer, "STOP_WAIT", 5.0)
    model = Model(["blank lines"])
    model.gates["list"].clear()
    w = world(model=model)
    await begun(w, model, monkeypatch, steering=True)
    await until(model, "list")
    assert model.kinds == ["alignment", "bug", "list"]

    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    assert await asyncio.wait_for(w.engine.hook("claude", stop), 1.0) is None
    model.gates["list"].set()
    await checked(w)
    assert "check" not in model.kinds


async def test_a_change_still_being_written_isnt_listed_or_checked_yet(world, monkeypatch):
    model = Model(["blank lines"])
    w = world(model=model)
    await begun(w, model, monkeypatch, settled=0.5)
    await asyncio.sleep(0.2)
    assert model.kinds == ["alignment", "bug"]
    await until(model, "check")
    assert model.kinds == ["alignment", "bug", "list", "check"]


async def test_nothing_of_the_checklist_begins_after_the_turns_first_stop(world, monkeypatch):
    """A finding holds the agent's stop and sends it on: what it changes then is reviewed, and
    the checklist is over for the turn, so its later stops wait for nothing new."""
    model = Model(["blank lines"], {"blank": [STRIPPED]})
    w = world(model=model)
    path = await begun(w, model, monkeypatch, steering=True)
    await checked(w)
    stop = {"hook_event_name": "Stop", "session_id": "s1"}
    assert (await w.engine.hook("claude", stop))["decision"] == "block"

    rewrite(Path(w.project), "rows = []", "rows = list()")
    w.write(path, command(w, "list", start=3, call="toolu_bash04"))
    await checked(w)
    assert model.kinds == ["alignment", "bug", "list", "check", "alignment", "bug"]
    assert await w.engine.hook("claude", stop) is None


async def test_a_worker_with_nothing_new_ends_and_the_next_review_starts_it_again(world, monkeypatch):
    monkeypatch.setattr(checklist, "IDLE_SECONDS", 0.1)
    model = Model(["blank lines"])
    w = world(model=model)
    path = await begun(w, model, monkeypatch)
    await checked(w)
    await asyncio.sleep(0.3)
    [state] = w.engine.checklists.values()
    assert state.worker.done() and model.kinds == ["alignment", "bug", "list", "check"]

    rewrite(Path(w.project), "rows = []", "rows = list()")
    w.write(path, command(w, "list", start=3, call="toolu_bash04"))
    await checked(w)
    assert model.kinds.count("check") == 2


async def test_a_check_that_fails_leaves_the_others(world, monkeypatch):
    model = Model(["blank lines", "tabs"], {"blank": [STRIPPED], "tabs": "not findings"})
    w = world(model=model)
    await begun(w, model, monkeypatch)
    await checked(w)
    # The reply that wasn't findings was asked for once more.
    assert model.kinds.count("check") == 3
    assert [finding["title"] for finding in w.store.findings()] == [STRIPPED["title"]]
    assert not w.engine.errors


async def test_the_checklist_is_a_setting(tmp_path):
    app = create_app(tmp_path / "data", watch=False)
    async with api(app) as client:
        assert (await client.get("/api/settings")).json()["checklist"] is False
        assert (await client.put("/api/settings", json={"checklist": True})).json()["checklist"] is True


async def test_checklist_does_not_run_when_bugs_are_disabled(world, monkeypatch):
    """Checklist searches for bugs; with Bugs off it makes no list or check calls."""
    model = Model(["blank lines"], {"blank": [STRIPPED]})
    w = world(model=model)
    await begun(w, model, monkeypatch, bugs=False)
    await checked(w)
    assert model.kinds == ["alignment"]
    assert w.store.findings() == []
