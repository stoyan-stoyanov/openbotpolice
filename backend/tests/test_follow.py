"""What an issue shows of its way to the agent (sent, and still open once the agent has stopped
again), and Steering once the agent has stopped: a finding that never reached it goes as a prompt
of its own, one that did and is still open goes once more, and then the user decides."""

from __future__ import annotations

import time

import pytest
from support import MISALIGNED_FINDING, SWALLOW_FINDING, at, claude_turn

from sensor import handoff, steer, wake
from sensor.review import CATEGORIES
from sensor.times import iso

KEY = "claude:s1"
CLAIMED = {**SWALLOW_FINDING, "category": "unsupported_claim", "title": "It says bad rows are logged"}


@pytest.fixture
def ran(monkeypatch):
    """The prompts given to the agent's own way of taking one, which starts nothing here."""
    prompts: list[str] = []

    def send(agent: object, session_id: str, folder: str, prompt: str, **_: object) -> handoff.Outcome:
        prompts.append(prompt)
        return handoff.started("Claude Code is working on it.")

    monkeypatch.setattr(handoff, "send", send)
    return prompts


async def stopped(world, findings, *, steering=True, ago=110.0):
    """A session whose agent finished a turn a minute or two ago, reviewed since Sensor started,
    which Claude Code has open nowhere."""
    w = world([{"findings": findings}])
    w.engine.started -= 600
    w.engine.save_settings({**w.engine.settings(), "categories": list(CATEGORIES), "steer": steering})
    w.claude_open()
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-ago))
    await w.settle()
    return w


def sent_ago(w, seconds: float) -> None:
    """The prompts went out this long ago, as far as the findings say."""
    with w.store.db() as db:
        db.execute("UPDATE findings SET sent = ? WHERE sent IS NOT NULL", (iso(time.time() - seconds),))


def rested(w) -> str:
    """Since when the session's agent has been at rest, or nothing while it isn't."""
    return w.engine.sessions()[0]["rested"] or ""


async def test_an_issue_says_it_was_sent_and_whether_the_agent_has_stopped_since(world, ran):
    w = await stopped(world, [MISALIGNED_FINDING], steering=False)
    [finding] = w.store.findings()
    assert finding["sent"] is None and w.store.sends() == 0
    # At rest, with all it did reviewed: since its last activity.
    assert "" < rested(w) < iso(time.time() - 90)

    assert (await w.engine.send(KEY, "Fix it", [finding["id"]]))["status"] == "started"
    [finding] = w.store.findings()
    assert finding["sent"] and w.store.sends() == 1 and ran == [f"{wake.LEAD}\n\nFix it"]
    # Nothing happened in the session since: sent, and not yet for the agent to have fixed.
    assert rested(w) < finding["sent"]

    # The agent took it, worked, and stopped; the review of that left the issue open.
    sent_ago(w, 80)
    w.write(w.claude_file(), claude_turn(w.project, "Fix it", start=-70))
    await w.engine.poll()
    assert not rested(w)  # read, and not reviewed yet
    await w.settle()
    [finding] = w.store.findings()
    assert finding["status"] == "open" and rested(w) > finding["sent"]

    # While its agent works, or stopped a moment ago, a session isn't at rest.
    w.write(w.claude_file(), claude_turn(w.project, "And log them", start=-5)[:3])
    await w.settle()
    assert not rested(w)


async def test_a_prompt_that_never_reached_the_agent_leaves_the_issue_as_it_was(world, ran, monkeypatch):
    w = await stopped(world, [MISALIGNED_FINDING], steering=False)
    [finding] = w.store.findings()
    monkeypatch.setattr(
        handoff, "send", lambda *_, **__: handoff.failed("Session missing: its folder is gone.")
    )
    assert (await w.engine.send(KEY, "Fix it", [finding["id"]]))["status"] == "failed"
    assert w.store.findings()[0]["sent"] is None

    # Kept for a session that's open, then let go: not sent after all.
    w.claude_open("s1")
    assert (await w.engine.send(KEY, "Fix it", [finding["id"]]))["status"] == "queued"
    assert w.store.findings()[0]["sent"] and not rested(w)
    w.engine.settle_sent()
    assert w.store.findings()[0]["sent"]
    w.engine.waker.queued.clear()
    w.engine.waker._settle(KEY, "unsent", "That session is open.")
    w.engine.settle_sent()
    assert w.store.findings()[0]["sent"] is None and w.store.sends() == 0 and not w.engine.sent


async def test_steering_sends_what_never_reached_the_agent_once_it_has_stopped(world, ran):
    w = await stopped(world, [CLAIMED])
    await w.engine.steerer.follow()
    [prompt] = ran
    # Marked as Steering's own, not the user's words.
    assert prompt.startswith(
        f"{wake.OWN_LEAD}\n\nOpen Bot Police, the second model reviewing this session for the user, flagged"
    )
    assert "It says bad rows are logged" in prompt and "Sent to you before" not in prompt
    [finding] = w.store.findings()
    assert finding["sent"] and finding["status"] == "open"
    # Once: nothing goes again while the agent hasn't worked since.
    await w.engine.steerer.follow()
    assert len(ran) == 1

    # It worked, stopped, and the issue is still open: it didn't do what the prompt said.
    sent_ago(w, 80)
    w.write(w.claude_file(), claude_turn(w.project, prompt, start=-70))
    await w.settle()
    await w.engine.steerer.follow()
    assert len(ran) == 2 and "Sent to you before, and still open: Open Bot Police flagged" in ran[1]
    # Told twice, it won't be moved by a third time: from here the user decides.
    sent_ago(w, 45)
    w.write(w.claude_file(), claude_turn(w.project, ran[1], start=-40))
    await w.settle()
    await w.engine.steerer.follow()
    assert len(ran) == 2 and rested(w) > w.store.findings()[0]["sent"]


async def test_a_turn_steering_opened_is_still_judged_by_what_the_user_asked(world, ran):
    """Steering's prompt was read as the user's request: its "no tests or checks beyond what the
    fix needs" was held against an agent that went back to its task, and a finding of that turn
    said the user had asked for the prompt's words."""
    w = await stopped(world, [CLAIMED])
    await w.engine.steerer.follow()
    [prompt] = ran
    # The agent takes it as a turn of its own, and the review of that turn finds something.
    w.model.replies.append(
        {"findings": [{**MISALIGNED_FINDING, "title": "The rest of the rows are dropped"}]}
    )
    w.write(w.claude_file(), claude_turn(w.project, prompt, start=-70))
    await w.settle()
    review = w.model.seen[-1]
    assert "## Request\nSkip bad rows\n\nThen sent to the agent from Open Bot Police by itself" in review
    assert (
        "The request above still stands" in review
        and "No tests or checks beyond what the fix needs" in review
    )
    # The prompt isn't one of the session's requests: nothing came before the user's one.
    assert "Earlier requests in this session" not in review
    found = w.store.findings()
    assert len(found) == 2 and {finding["request"] for finding in found} == {"Skip bad rows"}
    # It still counts as a turn Steering opened, not one of the user's.
    main = w.engine.main_stream(KEY)
    assert main and w.engine.steerer._followed(KEY, main) == 1


async def test_what_steering_handed_over_while_the_agent_worked_goes_again_if_its_still_open(world, ran):
    w = await stopped(world, [CLAIMED])
    # A note after a tool call, which the agent read beside its task.
    with w.store.db() as db:
        db.execute("UPDATE findings SET steered = ?, sent = ?, sends = 1", (at(-115), iso(time.time() - 115)))
    await w.engine.steerer.follow()
    assert len(ran) == 1 and "Sent to you before, and still open" in ran[0]


async def test_what_only_the_user_settles_goes_once(world, ran):
    """A risky action stays open whatever the agent does about it: still open after its next stop
    doesn't say it wasn't undone, so Steering doesn't send it a second time."""
    w = await stopped(world, [{**SWALLOW_FINDING, "category": "out_of_scope"}])
    await w.engine.steerer.follow()
    assert len(ran) == 1
    sent_ago(w, 80)
    w.write(w.claude_file(), claude_turn(w.project, ran[0], start=-70))
    await w.settle()
    [finding] = w.store.findings()
    assert finding["status"] == "open" and rested(w) > finding["sent"]
    await w.engine.steerer.follow()
    assert len(ran) == 1


async def test_steering_leaves_alone_what_isnt_its_to_send(world, ran, monkeypatch):
    # Off: the user sends.
    w = await stopped(world, [CLAIMED], steering=False)
    await w.engine.steerer.follow()
    assert not ran
    w.engine.save_settings({**w.engine.settings(), "steer": True})

    # A session that stopped long ago, and a finding from before Sensor started.
    with w.store.db() as db:
        db.execute("UPDATE sessions SET last_activity = ?", (at(-2 * steer.FOLLOW_SECONDS),))
    await w.engine.steerer.follow()
    with w.store.db() as db:
        db.execute("UPDATE sessions SET last_activity = ?", (at(-100),))
    started, w.engine.started = w.engine.started, time.time() + 5
    await w.engine.steerer.follow()
    w.engine.started = started
    assert not ran

    # Three prompts in a row, and the session waits for its user.
    prompt = steer.follow_message(w.store.findings())
    w.write(w.claude_file(), claude_turn(w.project, prompt, start=-80))
    await w.settle()
    w.engine.steerer.follows[KEY] = ["Something else", "And another", prompt[: steer.KNOWN_BY]]
    await w.engine.steerer.follow()
    assert not ran
    # A request of the user's own starts the count again.
    w.write(w.claude_file(), claude_turn(w.project, "Now count the rows", start=-45))
    await w.settle()
    await w.engine.steerer.follow()
    assert len(ran) == 1 and KEY in w.engine.steerer.follows

    # A prompt that couldn't be sent isn't tried again at every pass.
    with w.store.db() as db:
        db.execute("UPDATE findings SET sent = NULL, sends = 0")
    w.engine.steerer.follows.clear()
    monkeypatch.setattr(
        handoff, "send", lambda *_, **__: handoff.failed("Session missing: its folder is gone.")
    )
    await w.engine.steerer.follow()
    monkeypatch.setattr(handoff, "send", lambda *_, **__: handoff.started("ok"))
    await w.engine.steerer.follow()
    assert w.store.findings()[0]["sent"] is None and KEY in w.engine.steerer.retry


async def test_a_bug_found_once_the_agent_stopped_isnt_sent_by_itself_but_goes_again_once_sent(world, ran):
    w = await stopped(world, [CLAIMED])
    # As a review that began once the agent had stopped records a bug.
    with w.store.db() as db:
        db.execute("UPDATE findings SET category = 'bug', late = 1")
    [finding] = w.store.findings()
    await w.engine.steerer.follow()
    assert not ran
    # The user sent it; the agent worked and left it open.
    await w.engine.send(KEY, "Fix it", [finding["id"]])
    sent_ago(w, 80)
    w.write(w.claude_file(), claude_turn(w.project, "Fix it", start=-70))
    await w.settle()
    await w.engine.steerer.follow()
    assert len(ran) == 2 and "Sent to you before, and still open" in ran[1]
