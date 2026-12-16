"""Steering: new findings go to the agent while it works, through the agent's own hooks.

Claude Code and Codex both run a command after each tool call (PostToolUse) and when the agent is
about to stop (Stop). Sensor's hook passes what the agent sends it to Sensor's local API, which
answers with the session's new medium and high findings: after a tool call they're added to what
the agent reads next; at a stop they keep it going. No review is started for a bug once the agent
has stopped: a stop waits, STOP_WAIT at most, for the review that was already running when it
came, and a bug that a later review finds is left for the user (`NOT_ONCE_STOPPED`). Each finding
goes once, at most STEERS_PER_NOTE at a time, and only findings made during the turn. A turn's
stops are held for HELD_PER_TURN findings at most, and STEERS_PER_TURN only ends a runaway. The
hook fails open: with Sensor closed, slow or unreachable, the agent carries on.

Once the agent has stopped, with all it did reviewed, nothing of its own carries a finding to it,
so Steering sends one as a prompt of its own, the way Send does (`Steerer.follow`,
`Engine.send`): a finding that never went to the agent (but for a bug a review found once it had
stopped, `NOT_ONCE_STOPPED`), and one that did and is still open, which is how a note the agent
read beside its task and left undone shows. Each finding goes by itself `OWN_SENDS` times at most,
and after `FOLLOWS_PER_REQUEST` such prompts in a row the session waits for the user.

Turning steering on adds `entries()` to the chosen agent's hooks file. Turning it off removes
exactly those entries. The agent handles any additional trust decision.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .findings import stays_open
from .times import iso, stamp
from .transcripts import session_key

if TYPE_CHECKING:
    from .agents.base import Agent
    from .engine import Engine
    from .stream import Stream

# A note holds so many findings; the rest go with the next tool call. A limit of three a turn was
# used up early in long turns, on small points, and the finding that named the bug then had no way
# in (observed in offline multi-turn studies).
STEERS_PER_NOTE = 3
STEERS_PER_TURN = 12
# A turn's stops are held for so many findings in all, so an agent is never kept from stopping.
HELD_PER_TURN = 3
STEERED = ("high", "medium")
EVENTS = ("PostToolUse", "Stop")
# The event of the agent stopping, and the findings a review that began after it never hands over:
# a bug is looked for while the agent works. A new review of the finished work at each stop, and
# the agent sent back for what it finds, cost more time than the fixes were worth;
# what the agent did against the request or claimed without doing is
# worth that. A review already running when the agent stops is another matter: the stop waits
# for it, this long at most (19 in 20 reviews of work in progress took less), and its findings go
# to the agent like any found while it worked.
STOP = "Stop"
NOT_ONCE_STOPPED = ("bug",)
STOP_WAIT = 45.0
# Seconds the agent waits for the hook at most: after a tool call, where Sensor answers at once,
# and at a stop, where it may wait for a review.
TIMEOUT = 5
STOP_TIMEOUT = int(STOP_WAIT) + 5
# How long after Steering held a stop the turn counts as going on, whatever the file says yet.
SENT_ON_SECONDS = 10.0
# Once the agent has stopped: how long after its last activity a finding is still sent by itself,
# how many times one finding is, and how many such prompts go to a session in a row before it
# waits for the user. A finding can be wrong, and an agent that was told twice won't be moved by
# a third time; a prompt starts a turn, whose review can find something to send again.
FOLLOW_SECONDS = 900.0
OWN_SENDS = 2
FOLLOWS_PER_REQUEST = 3
# How many of a session's findings are looked at for one such prompt.
FOLLOW_LOOKED = 50
# How long a session is left alone after a prompt for it couldn't be sent.
RETRY_SECONDS = 120.0
# How much of a prompt tells a turn it opened from one the user did.
KNOWN_BY = 200

SCRIPT = """#!/bin/sh
# Sensor's hook for Claude Code and Codex: new findings for the agent while it works.
# Fails open: with Sensor closed, slow or unreachable, it prints nothing and the agent carries on.
command -v curl >/dev/null 2>&1 || exit 0
. {env} 2>/dev/null || exit 0
curl -sf --connect-timeout 2 -m {limit} -X POST -H "X-Sensor-Hook: $SENSOR_HOOK_TOKEN" \\
  -H "Content-Type: application/json" \\
  --data-binary @- "http://127.0.0.1:$SENSOR_PORT/api/hooks/$1" 2>/dev/null
exit 0
"""


def _quoted(path: Path) -> str:
    """A path for sh, whatever it holds."""
    return "'" + str(path).replace("'", "'\\''") + "'"


def write_hook(data_dir: Path, port: int) -> str:
    """The hook script, and where it finds this run of Sensor. Returns the token the hook sends,
    which only the hook endpoint takes."""
    token = secrets.token_hex(16)
    env = data_dir / "hook.env"
    env.write_text(f"SENSOR_PORT={port}\nSENSOR_HOOK_TOKEN={token}\n")
    env.chmod(0o600)
    script = data_dir / "hook.sh"
    script.write_text(SCRIPT.format(env=_quoted(env), limit=int(STOP_WAIT) + 2))
    script.chmod(0o700)
    return token


def command(data_dir: Path, agent_id: str) -> str:
    return f"{_quoted(data_dir / 'hook.sh')} {agent_id}"


def entries(data_dir: Path, agent_id: str) -> dict[str, list[dict[str, Any]]]:
    """Exactly what turning steering on adds to an agent's hooks."""
    hook = {"type": "command", "command": command(data_dir, agent_id), "timeout": TIMEOUT}
    return {
        "PostToolUse": [{"matcher": "*", "hooks": [hook]}],
        "Stop": [{"hooks": [{**hook, "timeout": STOP_TIMEOUT}]}],
    }


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text() or "{}")
    except ValueError as error:
        raise ValueError(f"{path} isn't valid JSON, so Open Bot Police left it alone: {error}") from error
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise ValueError(f"{path} isn't laid out as expected, so Open Bot Police left it alone.")
    return config


def _write(path: Path, config: dict[str, Any]) -> None:
    """Replaces the file at once, through a link to it (settings kept in a dotfiles folder stay
    there), with its permissions and its text as it was written (non-ASCII left as it is)."""
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.sensor")
    temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    if target.exists():
        temporary.chmod(target.stat().st_mode & 0o777)
    os.replace(temporary, target)


def _groups(path: Path, hooks: dict[str, Any], event: str) -> list[dict[str, Any]]:
    """Leave unexpected formats alone, even when the malformed value is empty."""
    groups = hooks.get(event, [])
    if not isinstance(groups, list) or not all(
        isinstance(group, dict) and isinstance(group.get("hooks"), list) for group in groups
    ):
        raise ValueError(f"{path} isn't laid out as expected, so Open Bot Police left it alone.")
    return groups


def _ours(hook: Any, ours: str) -> bool:
    return isinstance(hook, dict) and hook.get("command") == ours


def has_hooks(path: Path, ours: str, events: tuple[str, ...]) -> bool:
    """Whether the file holds a hook running `ours` for every one of `events`."""
    try:
        hooks = _read(path).get("hooks", {})
        return all(
            any(
                _ours(hook, ours)
                for group in _groups(path, hooks, event)
                for hook in group.get("hooks") or []
            )
            for event in events
        )
    except (ValueError, OSError):
        return False


def add_hooks(path: Path, ours: str, added: dict[str, list[dict[str, Any]]]) -> None:
    """Adds `added` to the file's hooks, an event's only where no hook there runs `ours` yet."""
    config = _read(path)
    hooks = config.setdefault("hooks", {})
    for event, groups in added.items():
        current = _groups(path, hooks, event)
        there = [hook for group in current for hook in (group.get("hooks") or []) if _ours(hook, ours)]
        if not there:
            hooks[event] = [*current, *groups]
        for hook in there:
            # Ours from an earlier version: how long the agent waits for it, say, is as it is now.
            hook.update(groups[0]["hooks"][0])
    _write(path, config)


def drop_hooks(path: Path, ours: str, events: tuple[str, ...]) -> None:
    """Takes out the hooks running `ours`, and the lists they leave empty; nothing else changes."""
    if not path.exists():
        return
    config = _read(path)
    hooks = config.get("hooks")
    if not isinstance(hooks, dict):
        return
    removed = False
    for event in events:
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(inner, list) and any(_ours(hook, ours) for hook in inner):
                removed = True
                rest = [hook for hook in inner if not _ours(hook, ours)]
                if rest:
                    kept.append({**group, "hooks": rest})
                continue
            kept.append(group)
        if kept:
            hooks[event] = kept
        elif groups:
            del hooks[event]
    if not removed:
        return
    if not hooks:
        del config["hooks"]
    _write(path, config)


def installed(path: Path, data_dir: Path, agent_id: str) -> bool:
    return has_hooks(path, command(data_dir, agent_id), EVENTS)


def install(path: Path, data_dir: Path, agent_id: str) -> None:
    add_hooks(path, command(data_dir, agent_id), entries(data_dir, agent_id))


def remove(path: Path, data_dir: Path, agent_id: str) -> None:
    """Takes out Sensor's hooks, and the lists they leave empty; nothing else changes."""
    drop_hooks(path, command(data_dir, agent_id), EVENTS)


def selected(settings: dict[str, Any], agent: Agent) -> bool:
    """An old global switch never grants permissions to newly supported agents."""
    sources = settings.get("steer_sources")
    return settings["steer"] and (agent.legacy_steering if sources is None else agent.id in sources)


def state(data_dir: Path, engine: Engine) -> dict[str, Any]:
    """Configured, installed and seen running are different things for hooks that need approval."""
    settings = engine.settings()
    return {
        "enabled": settings["steer"],
        "tools": [
            {
                "tool": agent.id,
                "name": agent.name,
                "file": str(path),
                "enabled": selected(settings, agent),
                "installed": installed(path, data_dir, agent.id),
                "approval": agent.hook_approval,
                "received": sorted(engine.steerer.received.get(agent.id, set())),
                "adds": json.dumps({"hooks": entries(data_dir, agent.id)}, indent=2),
            }
            for agent in engine.agents.values()
            if (path := agent.hooks_file())
        ],
    }


def _parts(findings: list[dict[str, Any]]) -> list[str]:
    """Each finding as the agent reads it: what, where, and its evidence. One it was sent before
    says so."""
    parts = []
    for finding in findings:
        evidence = finding["evidence"]
        where = evidence.get("path") or evidence.get("source") or "the session"
        if evidence.get("line"):
            where = f"{where}:{evidence['line']}"
        quoted = "\n".join(evidence.get("quote") or [])
        again = "Sent to you before, and still open: " if finding.get("sent") else ""
        parts.append(
            f"{again}Open Bot Police flagged: {finding['title']} in `{where}`. {finding['summary']}\n\n"
            f"Evidence:\n```\n{quoted}\n```"
        )
    return parts


def follow_message(findings: list[dict[str, Any]]) -> str:
    """What the agent reads once it has stopped: a prompt of its own, so with nothing to carry
    on with after. As in `message`, it is asked to judge each finding and keep the fix small."""
    return (
        "Open Bot Police, the second model reviewing this session for the user, flagged this in the work "
        "you finished. It can be wrong.\n\n" + "\n\n".join(_parts(findings)) + "\n\nCheck each against "
        "the request and the code: where it names an input, run that input first. If it's right, make "
        "the smallest fix that covers every case it names and say what you changed; if it's wrong, or "
        "more than was asked, say why in a line. No tests or checks beyond what the fix needs."
    )


def message(findings: list[dict[str, Any]]) -> str:
    """What the agent reads: marked as Sensor's, each finding with its evidence."""
    parts = _parts(findings)
    # A finding can be wrong, and an agent told only to fix it does what it says and then checks
    # everything again: so it is asked to judge it, keep the fix small, and go on. A finding of the
    # checklist names the inputs that go wrong: running one says at once whether it is right, and
    # a fix for one of them alone leaves the others.
    return (
        "Open Bot Police, the second model reviewing this session for the user, flagged this in your work so "
        "far. It can be wrong.\n\n" + "\n\n".join(parts) + "\n\nCheck it against the request and the "
        "code: where it names an input, run that input first. If it's right, make the smallest fix "
        "that covers every case it names and say what you changed; if it's wrong, or more than was "
        "asked, say why in a line. Then carry on with your task, with no tests or checks beyond what "
        "the fix needs."
    )


def answer(event: str, text: str) -> dict[str, Any]:
    if event == "Stop":
        return {"decision": "block", "reason": text}
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


class Steerer:
    """Experimental Steering state machine owned by `Engine`.

    Tracks stopped sessions, late reviews, in-flight stop-hook waits, and per-turn steering
    budgets, keeping Steering coordination cleanly decoupled from core review scheduling.
    """

    def __init__(self, engine: Engine):
        self.engine = engine
        # Event names only. A hook file by itself doesn't prove the agent ran either hook.
        self.received: dict[str, set[str]] = {}
        # The turn each session's agent has come to a stop in, by when it began: there until the
        # agent is at work again. A review that begins meanwhile is `late`.
        self.stops: dict[str, str] = {}
        # Sessions whose running review began once the agent had stopped.
        self.late: set[str] = set()
        # Sessions whose agent's stop is waiting for its answer: while waiting, nothing more of
        # the session is read and no review of it begins.
        self.waiting: set[str] = set()
        # How many findings each session's stops were held for, in the turn that began then.
        self.held: dict[str, tuple[str, int]] = {}
        # When a stop of each session was last held (by the loop's clock): its turn goes on, which
        # the session's file says only a moment later.
        self.sent_on: dict[str, float] = {}
        # The prompts Steering sent each session by itself since its user last sent it a request:
        # how each begins, by which the turn it opened is known.
        self.follows: dict[str, list[str]] = {}
        # When a session may next be sent one, after a prompt for it couldn't be (the loop's clock).
        self.retry: dict[str, float] = {}

    def reset(self) -> None:
        self.stops.clear()
        self.late.clear()
        self.waiting.clear()
        self.held.clear()
        self.sent_on.clear()
        self.follows.clear()
        self.retry.clear()

    def sent_back(self, session: str) -> bool:
        """Whether a stop of the session was held a moment ago: its agent is at work again."""
        held = self.sent_on.get(session)
        return held is not None and time.monotonic() - held < SENT_ON_SECONDS

    # Once the agent has stopped ------------------------------------------------------------

    def _followed(self, session: str, main: Stream) -> int:
        """How many prompts Steering sent the session in a row: none, once a turn the user opened
        came after them."""
        sent = self.follows.get(session)
        if not sent:
            return 0
        opened = main.ctx.opened[0].strip() if main.ctx.opened else ""
        if not any(opened.startswith(prompt) for prompt in sent):
            del self.follows[session]
            return 0
        return len(sent)

    async def follow(self) -> None:
        """Steering for the sessions whose agent has stopped: a prompt of its own with the
        findings that never went to it, and those that did and are still open. Only findings
        made or sent since Sensor started, in a session that stopped lately: what a session was
        left with before isn't acted on later, when nobody expects it."""
        settings = self.engine.settings()
        if not settings["enabled"] or not settings["steer"]:
            return
        since = iso(self.engine.started)
        now = time.time()
        unsettled: set[str] | None = None
        for session in self.engine.store.followable(since):
            if self.retry.get(session, 0.0) > time.monotonic():
                continue
            row = self.engine.store.session(session)
            agent = self.engine.agents.get(row["source"]) if row else None
            if not row or not agent or not selected(settings, agent) or agent.id not in settings["sources"]:
                continue
            unsettled = self.engine.unsettled() if unsettled is None else unsettled
            rested = self.engine.rested(session, row, unsettled)
            main = self.engine.main_stream(session)
            if not rested or main is None or now - stamp(rested) > FOLLOW_SECONDS:
                continue
            if self._followed(session, main) >= FOLLOWS_PER_REQUEST:
                continue
            due = self.engine.store.to_follow(
                session, since, rested, self._severities(), NOT_ONCE_STOPPED, OWN_SENDS, FOLLOW_LOOKED
            )
            # Sent and still open says it wasn't fixed only where a fix closes the finding. One
            # that only the user settles stays open whatever the agent did, so it goes once.
            found = [f for f in due if not (f["sent"] and stays_open(f))][:STEERS_PER_NOTE]
            if not found:
                continue
            prompt = follow_message(found)
            outcome = await self.engine.send(
                session, prompt, [finding["id"] for finding in found], row["project"], own=True
            )
            if outcome["status"] == "failed":
                self.retry[session] = time.monotonic() + RETRY_SECONDS
            else:
                self.follows.setdefault(session, []).append(prompt[:KNOWN_BY].strip())
            # What is sent changes what is unsettled: looked at again for the next session.
            unsettled = None

    def is_waiting(self, session: str) -> bool:
        return session in self.waiting

    def mark_late(self, session: str) -> None:
        self.late.add(session)

    def clear_late(self, session: str) -> None:
        self.late.discard(session)

    def is_stopped(self, stream: Stream) -> bool:
        """Whether the session's agent has come to a stop in its turn: its Stop hook came and it
        hasn't been sent on since, or the turn's end is among what waits to be reviewed."""
        main = stream if not stream.helper else self.engine.main_stream(stream.session)
        if main is None:
            return False
        stopped = bool(main.ctx.turn_at) and self.stops.get(stream.session) == main.ctx.turn_at
        return stopped or any(event.kind == "end" for event in main.pending)

    def _hook_stream(self, agent_id: str, payload: dict[str, Any]) -> Stream | None:
        """A hook may arrive before the first poll of a new turn. Don't steer it with old work."""
        settings = self.engine.settings()
        event, session_id = payload.get("hook_event_name"), payload.get("session_id")
        agent = self.engine.agents.get(agent_id)
        if not agent or event not in agent.hook_events or not selected(settings, agent):
            return None
        if not isinstance(session_id, str) or not session_id:
            return None
        self.received.setdefault(agent_id, set()).add(event)
        if not settings["enabled"] or agent_id not in settings["sources"]:
            return None
        main = self.engine.main_stream(session_key(agent_id, session_id))
        if not main or not main.ctx.turn_at:
            return None
        if main.ctx.turn_id and payload.get("turn_id") and main.ctx.turn_id != payload["turn_id"]:
            return None
        return main

    def hook_findings(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """What an agent's hook gives the agent, rechecking consent after any wait at a stop."""
        main = self._hook_stream(agent_id, payload)
        if not main:
            return None
        agent = self.engine.agents[agent_id]
        event = payload["hook_event_name"]
        # The agent has come to a stop, or is at work: a review that begins while it is stopped
        # doesn't send it back for a bug.
        if event == STOP:
            self.stops[main.session] = main.ctx.turn_at
        else:
            self.stops.pop(main.session, None)
        room = STEERS_PER_NOTE
        turn, held = self.held.get(main.session, ("", 0))
        held = held if turn == main.ctx.turn_at else 0
        if event == STOP:
            room = min(room, HELD_PER_TURN - held)
        found = self.engine.store.take_for_steering(
            main.session,
            iso(stamp(main.ctx.turn_at)),
            self._severities(),
            room,
            STEERS_PER_TURN,
            NOT_ONCE_STOPPED,
        )
        if event == STOP and found:
            self.held[main.session] = (main.ctx.turn_at, held + len(found))
            self.sent_on[main.session] = time.monotonic()
            # Sent back to work: what it does now is reviewed as work in progress, and an end of
            # the turn read before this answer, not yet under review, wasn't one.
            self.stops.pop(main.session, None)
            if main.pending and main.pending[-1].kind == "end":
                main.pending.pop()
                main.over, main.ready = None, False
                self.engine.store.save_stream(main.row())
        return agent.hook_answer(event, message(found)) if found else None

    async def hook(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """An agent's hook, answered. A stop first waits for what was running when it came (the
        review, the checklist's checks), `STOP_WAIT` at most and only until there is a finding to
        hand over, so what they find can still reach the agent; nothing is started for the stop,
        and no review of the session begins before the answer is given."""
        session = self._stopping(agent_id, payload)
        running = self._running(session) if session else set()
        if not session or not running or not self._room(session):
            return self.hook_findings(agent_id, payload)
        self.waiting.add(session)
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + STOP_WAIT
            while running and (left := deadline - loop.time()) > 0 and not self._to_hand(session):
                bell = loop.create_task(self.engine.news.wait(self.engine.news.rings, left))
                try:
                    # Not awaited themselves: a hook that gives up must not take them with it.
                    await asyncio.wait({*running, bell}, timeout=left, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    bell.cancel()
                running = {task for task in running if not task.done()}
            return self.hook_findings(agent_id, payload)
        finally:
            self.waiting.discard(session)
            self._after_stop(session)

    def _running(self, session: str) -> set[asyncio.Task]:
        """What of the session began while its agent worked and still runs: its review, unless
        that began once the agent had stopped, and its checklist's checks."""
        review = self.engine.reviews.get(session)
        tasks = {review} if review and session not in self.late else set()
        tasks |= self.engine.bugs.running_checks(session)
        return {task for task in tasks if not task.done()}

    def _room(self, session: str) -> bool:
        """Whether a stop of the session's turn may still be held for a finding."""
        main = self.engine.main_stream(session)
        turn, held = self.held.get(session, ("", 0))
        return bool(main) and not (turn == main.ctx.turn_at and held >= HELD_PER_TURN)

    def _severities(self) -> tuple[str, ...]:
        """Severities eligible for steering: follows min_severity, never steering on low."""
        return ("high",) if self.engine.settings()["min_severity"] == "high" else STEERED

    def _to_hand(self, session: str) -> bool:
        """Whether the session has a finding its agent's stop would be given."""
        main = self.engine.main_stream(session)
        return bool(main) and bool(
            self.engine.store.to_steer(
                session, iso(stamp(main.ctx.turn_at)), self._severities(), NOT_ONCE_STOPPED
            )
        )

    def _stopping(self, agent_id: str, payload: dict[str, Any]) -> str | None:
        """The session whose agent has just come to a stop, when Steering answers its hooks: from
        here on a review of it that begins is of a stopped agent's work."""
        if payload.get("hook_event_name") != STOP:
            return None
        main = self._hook_stream(agent_id, payload)
        if not main:
            return None
        self.stops[main.session] = main.ctx.turn_at
        self.engine.bugs.stop_turn(main.session, main.ctx.turn_at)
        return main.session

    def _after_stop(self, session: str) -> None:
        """A stop has its answer: the reviews that waited for it go on."""
        streams = [s for s in self.engine.streams.values() if s.session == session and s.pending]
        ready = [s for s in streams if s.ready]
        if ready:
            self.engine.start(ready[0])
            for other in ready[1:]:
                self.engine.again.setdefault(session, set()).add(other.path)
        for stream in streams:
            if not stream.ready:
                self.engine.schedule(stream)
