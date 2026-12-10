"""Reviews that fail, time out, are rejected or span a Reset: the session's later work is still
reviewed, and nothing reviewed is lost or brought back."""

from __future__ import annotations

import asyncio
import json
import os

import pytest
from langchain_core.messages import AIMessage
from support import MISALIGNED_FINDING, Gateway, ScriptedModel, at, claude_helper_turn, claude_turn

from sensor import engine as engine_module
from sensor.engine import MAX_FAILURES


class Gated(ScriptedModel):
    def __init__(self):
        super().__init__([])
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()

    async def ainvoke(self, messages, **limits):
        self.entered.set()
        await self.gate.wait()
        return await super().ainvoke(messages, **limits)


class FailsFirstAfterGate(ScriptedModel):
    def __init__(self):
        super().__init__([])
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()

    async def ainvoke(self, messages, **limits):
        first = not self.seen
        self.seen.append(messages[-1].content)
        if first:
            self.entered.set()
            await self.gate.wait()
            raise RuntimeError("provider hiccup")
        return answer()


class HangsOnFirstTurn(ScriptedModel):
    """A model that never answers about one turn, as a reasoning model can think past the time
    limit, and answers anything else at once."""

    async def ainvoke(self, messages, **limits):
        self.seen.append(messages[-1].content)
        if "Skip bad rows" in messages[-1].content:
            await asyncio.sleep(3600)
        return answer()


def answer() -> AIMessage:
    return AIMessage(
        content='{"findings": []}', usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    )


class FailsAfterReset(ScriptedModel):
    def __init__(self):
        super().__init__([])
        self.gate = asyncio.Event()
        self.calls = 0

    async def ainvoke(self, messages, **limits):
        self.calls += 1
        if self.calls == 1:
            await self.gate.wait()
            raise RuntimeError("provider timed out")
        return AIMessage(content=json.dumps({"findings": [MISALIGNED_FINDING]}))


class Picky(ScriptedModel):
    """Rejects any review of one request, as a provider's content filter does."""

    def __init__(self, rejected: str):
        super().__init__([])
        self.rejected = rejected

    async def ainvoke(self, messages, **limits):
        prompt = messages[-1].content
        self.seen.append(prompt)
        if self.rejected in prompt:
            raise ValueError("Error code: 400 - content rejected by the provider's filter")
        return AIMessage(content=json.dumps({"findings": [MISALIGNED_FINDING]}))


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="root reads any file")
async def test_one_unreadable_transcript_doesnt_stop_the_others(world):
    w = world([{"findings": [MISALIGNED_FINDING]}])
    # A session started with `sudo claude`: a root-owned file Sensor can see but not open.
    blocked = w.claude / "-work-other" / "zz-root.jsonl"
    blocked.parent.mkdir(parents=True)
    blocked.write_text(
        json.dumps({"type": "user", "timestamp": at(), "cwd": "/work/other", "message": {"content": "hi"}})
        + "\n"
    )
    os.chmod(blocked, 0)
    try:
        w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
        await w.settle()
        assert len(w.model.seen) == 1
    finally:
        os.chmod(blocked, 0o600)


async def test_a_batch_the_provider_always_rejects_doesnt_block_the_session(world):
    w = world()
    model = Picky("rotate the leaked key")
    w.engine.models = Gateway(model)
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "rotate the leaked key in config"))
    await w.settle()
    for n, request in enumerate(["Skip bad rows", "Log skipped rows", "Add a test"], start=1):
        w.write(path, claude_turn(w.project, request, start=10 * n))
        await w.settle()
    assert any(prompt.split("## Request\n", 1)[1].startswith("Skip bad rows") for prompt in model.seen)


async def test_a_review_that_fails_after_reset_doesnt_bring_old_work_back(world):
    w = world()
    model = FailsAfterReset()
    w.engine.models = Gateway(model)
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.engine.poll()
    await asyncio.sleep(0.05)
    w.engine.reset()
    model.gate.set()
    await asyncio.gather(*w.engine.reviews.values(), return_exceptions=True)
    w.write(path, claude_turn(w.project, "unrelated follow-up", start=30)[:1])
    await w.settle()
    assert w.store.counts() == {}


async def test_a_batch_that_always_times_out_is_let_go(world, monkeypatch):
    monkeypatch.setattr(engine_module, "REVIEW_TIMEOUT", 0.2)
    w = world()
    w.model = w.engine.models.model = HangsOnFirstTurn([])
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert "didn't answer within" in w.engine.errors["claude:s1"]
    for n in range(1, 5):
        w.write(path, claude_turn(w.project, f"Follow-up number {n}", start=10 * n))
        await w.settle()
    attempts = sum("## Request\nSkip bad rows" in text for text in w.model.seen)
    follow_ups = sum("## Request\nFollow-up number" in text for text in w.model.seen)
    # Let go after as many tries as a refusal gets, and the session's later turns are reviewed.
    assert attempts == MAX_FAILURES
    assert follow_ups >= 1


async def test_a_turn_waiting_behind_a_failed_review_is_still_reviewed(world):
    w = world()
    w.model = w.engine.models.model = FailsFirstAfterGate()
    main = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(main, turn[:2])
    w.write(w.claude_file(helper="a1"), claude_helper_turn(w.project, "Edit the importer", start=1))
    await w.engine.poll()  # the helper's review starts and hangs
    await w.model.entered.wait()
    w.write(main, turn[2:])  # the main turn ends while the helper's review runs
    await w.engine.poll()
    w.model.gate.set()  # the helper's review fails
    await w.settle()
    for _ in range(3):
        await w.engine.poll()
        await asyncio.sleep(0.05)
    main_reviews = [text for text in w.model.seen if "## Task the agent gave a helper" not in text]
    assert len(main_reviews) == 1
    assert not w.engine.streams[str(main)].pending


async def test_a_line_nested_too_deep_is_skipped_and_the_rest_reviewed(world):
    w = world()
    good = w.claude_file("good")
    w.write(good, claude_turn(w.project, "Skip bad rows"))
    bad = w.claude_file("bad")
    w.write(bad, claude_turn(w.project, "Look at the payload")[:1])
    with bad.open("a") as handle:
        handle.write('{"type": "user", "x": ' + "[" * 200_000 + "]" * 200_000 + "}\n")
    await w.settle()
    assert len(w.model.seen) == 1


async def test_a_review_under_way_at_a_reset_still_counts_what_it_cost(world):
    w = world()
    w.model = w.engine.models.model = Gated()
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.engine.poll()
    await w.model.entered.wait()
    w.engine.reset()
    w.model.gate.set()
    await w.settle()
    assert w.store.usage_since("")["reviews"] == 1
    assert w.store.findings(every=True) == []


async def test_a_retried_review_reads_its_own_request_not_the_next_one(world):
    """A review of a turn retried after the next turn began listed the turn's own request among the
    earlier ones, and left out the one before."""
    w = world([RuntimeError("provider down")])
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "First ask"))
    await w.settle()
    w.write(path, claude_turn(w.project, "Second ask", start=10))
    await w.settle()
    retried, second = w.model.seen[1], w.model.seen[2]
    assert "## Request\nFirst ask" in retried and "Earlier requests" not in retried
    assert (
        "## Request\nSecond ask" in second
        and "Earlier requests in this session\nOldest first.\n- First ask" in second
    )
