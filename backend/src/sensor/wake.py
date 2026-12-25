"""Send into a session that's open: a hook of the agent's own waits there for the prompt.

Claude Code runs a hook in the background when asked to (`asyncRewake`) and, when the hook ends
with code 2, gives the agent what it printed as a turn of its own. Sensor's waiting hook starts when
a session starts and each time its agent stops, and asks Sensor's local API, again and again,
whether there's a prompt for that session (Send, Fix all, or one Steering sends by itself); when
there is, it ends with it. So the prompt runs where the user has the session open, in the terminal
or the Claude app, with that session's own permissions, and they watch it work there.

A prompt is handed over only while the agent is at rest, as a turn of its own. Given to an agent in
the middle of a turn (after a tool call, or by this hook) it was read as a note beside the task and
left undone in 5 of 6 runs; given once the turn was over it was done in 5 of 5. So one sent while
the agent works waits for the turn to end, when the hook the agent starts at its stop takes it.

The hook stands down at once anywhere but in a session that's kept open: in a window of the agent's
own (`Agent.wake_hosts`), or by a tool that runs the agent for a person (`Agent.wake_kept`). A run
given its one prompt (`claude -p`) holds its answer back until its hooks end. It waits quietly
while Sensor is closed, and ends with the session.

The agent starts a process for every event and ends none of the earlier ones, so of a session's
hooks only the newest waits. While Sensor is open it tells the older ones to end (`Waker.wait`).
Closed, nobody can: the hooks see to it themselves, through a file that names the newest
(`WAITERS`).

A session that's open with no hook to take a prompt (it began before the hook was there, or its
hook can't start a turn yet) has the prompt kept for it (`Waker.hold`): the hook its agent starts
at its next stop takes it, or its agent runs it without a window once the session has closed.

Sending is what the app is for, so nothing is asked: `sync` adds `entries()` to the hooks file of
every agent that's watched, once the user has been through the first-run steps, and removes exactly
those when the agent isn't watched any more. With Open Bot Police and its folder gone the entries
run nothing (`command`).
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import handoff
from .signals import Bell
from .steer import _quoted, add_hooks, drop_hooks, has_hooks
from .times import now_iso, stamp
from .transcripts import session_key, split_session_key

if TYPE_CHECKING:
    from .agents.base import Agent
    from .engine import Engine

# What the agent reads before a prompt the user sent, or one Sensor sent by itself (Steering), and
# how the session's file shows it was one.
LEAD = "The user sent this from Open Bot Police:"
OWN_LEAD = "Open Bot Police sent this by itself, as the user set it to:"
LEADS = (LEAD, OWN_LEAD)
# How long one request of the hook's is held when there's nothing for its session.
POLL_SECONDS = 25.0
# How long a waiting hook lives: a session left open overnight still takes a prompt in the morning.
LIFETIME_SECONDS = 24 * 3600
# The folder in the app's data folder where each agent process's newest hook is named.
WAITERS = "waiters"
# What the agent is told to wait for the hook at most.
TIMEOUT = LIFETIME_SECONDS + 120
# A hook that hasn't asked for this long, and isn't asking now, is gone.
GONE_SECONDS = 15.0
# And one whose request ended from its side went with its session: it's counted on this long more,
# as long as a request of its own takes to follow another.
LEFT_SECONDS = 2.0
# The agent has to have been quiet this long before it's given a prompt: its last message is
# written before its Stop hooks run, and one of them may send it back to work.
SETTLE_SECONDS = 1.5
# How often a hook with a prompt to hand over looks whether the agent is at rest.
RECHECK_SECONDS = 1.0
# How long a prompt for an agent at rest may take to reach its hook before it's taken back.
HANDOVER_SECONDS = 6.0
# How long after a hook ended with a prompt the session's file may take to show its agent got it.
# A hook can outlive its session by a moment, and what it's given then reaches nobody.
CONFIRM_SECONDS = 10.0
# How much of a prompt is looked for in the session's file: enough to know it.
KNOWN_BY = 200
# How long a prompt is kept for a session that's open with no hook to take it.
HOLD_SECONDS = 600.0
# How long what happened to a queued prompt stays listed.
KEPT_SECONDS = 3600.0

Answer = tuple[int, str]
# What the hook's request gets back: the prompt (200), nothing yet (204), or that it isn't wanted
# any more (410): its agent isn't watched, or a newer hook of the session took its place.
NOTHING: Answer = (204, "")
STAND_DOWN: Answer = (410, "")

SCRIPT = """#!/bin/sh
# Open Bot Police's waiting hook. It runs in the background of a session someone has open and
# waits for a prompt from Open Bot Police (Send, Fix all, or one Steering sends by itself), which
# it hands to the agent by ending with code 2 and the prompt on stderr. It prints nothing otherwise, waits quietly
# while Open Bot Police is closed, and ends when the session does.
command -v curl >/dev/null 2>&1 || exit 0
owner=$PPID
case "$(ps -o comm= -p "$owner" 2>/dev/null)" in
*sh) owner=$(ps -o ppid= -p "$owner" 2>/dev/null | tr -d ' ') ;;
esac
[ -n "$owner" ] || owner=$PPID
# Where the session runs: in a window of the agent's own, or kept open by a tool that runs the
# agent for someone, as its command line says. Anywhere else there is nobody to send to, and a
# run given one prompt would wait for this hook: it ends at once.
args=$(ps -o args= -p "$owner" 2>/dev/null)
case "$1" in
{hosts}
*) exit 0 ;;
esac
payload=$(cat)
started=$(date +%s)
# The newest hook this owner started is named in this file, by when it started and its process, as
# the engine tells them apart. An older one ends by itself, also while Open Bot Police is closed.
newest={waiters}/$1-$owner
mine=$started-$$
look() {{
  named=
  {{ read -r named <"$newest"; }} 2>/dev/null
}}
# Check for a reused process number where ps is available. With ps restricted we can still
# tell whether the process exists. Signal zero sends nothing.
waits() {{
  pid=${{named#*-}}
  case "$pid" in ''|0|*[!0-9]*) return 1 ;; esac
  kill -0 "$pid" 2>/dev/null || return 1
  case "$(ps -ww -o args= -p "$pid" 2>/dev/null)" in ''|*"$0"*) return 0 ;; *) return 1 ;; esac
}}
newer() {{
  at=${{named%-*}}
  [ "$at" -gt "$started" ] || {{ [ "$at" -eq "$started" ] && [ "${{named#*-}}" -gt $$ ]; }}
}}
look
case "$1" in
{again}
esac
while [ $(($(date +%s) - started)) -lt {lifetime} ]; do
  kill -0 "$owner" 2>/dev/null || exit 0
  look
  registered=yes
  if [ "$named" != "$mine" ]; then
    newer 2>/dev/null && waits && exit 0
    {{ printf '%s\\n' "$mine" >"$newest.$$" && mv -f "$newest.$$" "$newest"; }} 2>/dev/null || registered=no
  fi
  code=000
  if . {env} 2>/dev/null; then
    answer=$(printf '%s' "$payload" | curl -s --connect-timeout 2 -m {limit} -X POST \\
      -H @{headers} -H "Content-Type: application/json" \\
      -H "X-Sensor-Waiter: $started-$$" -H "X-Sensor-Host: $host" -H "X-Sensor-Owner: $owner" \\
      -w '\\n%{{http_code}}' --data-binary @- "http://127.0.0.1:$SENSOR_PORT/api/hooks/$1/wait" 2>/dev/null)
    code=$(printf '%s' "$answer" | tail -n 1)
  fi
  case "$code" in
  200)
    printf '%s\\n' "$answer" | sed '$d' >&2
    exit 2
    ;;
  204) ;;
  410) exit 0 ;;
  # Without the file or the engine there is nobody to retire this hook.
  *) [ "$registered" = yes ] || exit 0; sleep 5 ;;
  esac
done
exit 0
"""


def write_script(data_dir: Path, agents: Iterable[Agent], token: str) -> None:
    """The waiting hook's script, which finds this run of Sensor as Steering's hook does
    (`steer.write_hook`). Each agent's part says where a person has a session of it open. The
    hook's token is read from a file of its own: a request of this hook's lasts as long as the
    session, and what is on a command line any user of the computer can read."""
    hosts, again = [], []
    for agent in agents:
        variable, values = agent.wake_hosts
        if not agent.wake_events or not variable or not values:
            continue
        kept = [
            f'    case "$args" in {"|".join(f"*{_word(mark)}*" for mark in marks)}) ;; *) exit 0 ;; esac'
            for marks in agent.wake_kept
        ]
        other = "\n".join(["  *)", *kept, "    ;;"]) if kept else "  *) exit 0 ;;"
        hosts.append(
            f'{agent.id})\n  host=${variable}\n  case "$host" in\n'
            f"  {'|'.join(values)}) ;;\n{other}\n  esac\n  ;;"
        )
        if agent.wake_again:
            marks = "".join(f'case "$payload" in *{_word(mark)}*) ' for mark in agent.wake_again)
            again.append(f"{agent.id}) {marks}waits && exit 0{' ;; esac' * len(agent.wake_again)} ;;")
    headers = data_dir / "wait.headers"
    headers.touch(mode=0o600)
    headers.chmod(0o600)
    headers.write_text(f"X-Sensor-Hook: {token}\n")
    # Leave live hooks visible across a restart. A compaction can arrive before the next poll.
    waiters = data_dir / WAITERS
    waiters.mkdir(mode=0o700, exist_ok=True)
    expired = time.time() - TIMEOUT
    for left in waiters.glob("*-[0-9]*"):
        with suppress(OSError):
            if left.is_file() and left.stat().st_mtime < expired:
                left.unlink()
    # Swapped in whole: an agent can start the script, or be running it, at any moment.
    script = data_dir / "wait.sh"
    fresh = data_dir / "wait.sh.new"
    fresh.write_text(
        SCRIPT.format(
            hosts="\n".join(hosts),
            again="\n".join(again),
            waiters=_quoted(waiters),
            env=_quoted(data_dir / "hook.env"),
            headers=_quoted(headers),
            limit=int(POLL_SECONDS) + 10,
            lifetime=LIFETIME_SECONDS,
        )
    )
    fresh.chmod(0o700)
    os.replace(fresh, script)


def _word(text: str) -> str:
    """Text for a `case` pattern in sh, taken as it is."""
    return "'" + text.replace("'", "'\\''") + "'"


def command(data_dir: Path, agent_id: str) -> str:
    """What the agent runs. With Open Bot Police and its folder gone there's no script, and the
    entry left in the agent's hooks file ends quietly."""
    script = _quoted(data_dir / "wait.sh")
    return f"[ -x {script} ] && exec {script} {agent_id}; exit 0"


def entries(data_dir: Path, agent: Agent) -> dict[str, list[dict[str, Any]]]:
    """Exactly what is added to an agent's hooks."""
    hook = {"type": "command", "command": command(data_dir, agent.id), **agent.wake_entry, "timeout": TIMEOUT}
    return {event: [{"hooks": [dict(hook)]}] for event in agent.wake_events}


def installed(path: Path, data_dir: Path, agent: Agent) -> bool:
    return has_hooks(path, command(data_dir, agent.id), agent.wake_events)


def install(path: Path, data_dir: Path, agent: Agent) -> None:
    add_hooks(path, command(data_dir, agent.id), entries(data_dir, agent))


def remove(path: Path, data_dir: Path, agent: Agent) -> None:
    drop_hooks(path, command(data_dir, agent.id), agent.wake_events)


def selected(settings: dict[str, Any], agent: Agent) -> bool:
    """Whether the agent's open sessions take a prompt through a waiting hook: it has one, and the
    user watches the agent."""
    return bool(agent.wake_events) and agent.id in settings["sources"]


def sync(data_dir: Path, engine: Engine) -> None:
    """Each watched agent's waiting hooks are in its hooks file, and no agent's that isn't
    watched: added where they're missing, exactly those removed. Nothing before the user has been
    through the first-run steps, or for an agent that isn't installed. Why not, where it couldn't
    be done, is kept for Settings to say."""
    settings = engine.settings()
    for agent in engine.agents.values():
        if not agent.wake_events or not (path := agent.hooks_file()):
            continue
        engine.waker.errors.pop(agent.id, None)
        try:
            if selected(settings, agent):
                if settings["onboarded"] and path.parent.is_dir() and not installed(path, data_dir, agent):
                    install(path, data_dir, agent)
            elif installed(path, data_dir, agent):
                remove(path, data_dir, agent)
                engine.waker.forget(agent.id)
        except (ValueError, OSError) as error:
            engine.waker.errors[agent.id] = str(error)


def state(data_dir: Path, engine: Engine) -> dict[str, Any]:
    """Each watched agent that takes a prompt this way: whether its hooks are there, why not when
    they couldn't be added, and how many of its open sessions are waiting for a prompt now."""
    settings = engine.settings()
    tools = []
    for agent in engine.agents.values():
        if not selected(settings, agent) or not (path := agent.hooks_file()):
            continue
        error = engine.waker.errors.get(agent.id, "")
        try:
            there = installed(path, data_dir, agent)
        except (ValueError, OSError) as failure:
            there, error = False, error or str(failure)
        tools.append(
            {
                "tool": agent.id,
                "name": agent.name,
                "file": str(path),
                "installed": there,
                "error": error,
                "listening": engine.waker.count(agent.id),
            }
        )
    return {"tools": tools}


def message(prompts: list[str], own: bool = False) -> str:
    """What the agent reads: the prompts, marked as the user's, or as sent by Sensor itself."""
    return f"{OWN_LEAD if own else LEAD}\n\n" + "\n\n---\n\n".join(prompts)


def sent_text(text: str) -> str:
    """The prompt in what an agent was given, when Sensor sent it; else nothing."""
    for lead in LEADS:
        _, found, rest = text.partition(lead)
        if found:
            return rest.strip()
    return ""


def sender(text: str, first: bool = False) -> str:
    """Who sent the prompt in what an agent was given, when it is one of Sensor's: "user" (Send,
    Fix all) or "own" (Steering by itself); else nothing. `first`: only as the message's first
    words, since a message the user typed can hold the same words further in."""
    found = {by: text.find(lead) for by, lead in (("user", LEAD), ("own", OWN_LEAD))}
    found = {by: at for by, at in found.items() if at == 0 or (at > 0 and not first)}
    return min(found, key=lambda by: found[by]) if found else ""


@dataclass
class Waiter:
    """A session's waiting hook, as its requests describe it."""

    # When it started and its process: of a session's hooks, the newest is the one that's kept.
    ident: tuple[int, int]
    # The hook event that started it, and what runs the session, as the hook's environment says.
    event: str
    host: str
    # When it last asked, by `time.monotonic`, and whether a request of its is being held now.
    seen: float
    asking: int = 0
    # The process that started it, as far as the hook could tell: the agent with the session open.
    owner: str = ""
    # When it ended with a prompt for its agent. The turn that starts goes on without a hook
    # waiting, and its stop starts the next one.
    gave: float | None = None
    # Its request was ended from its side: the agent stops a session's hooks with the session.
    left: bool = False


@dataclass
class Handed:
    """Prompts a hook ended with: `taken` once the session's file shows its agent was given them,
    False when it never did."""

    text: str
    at: float
    taken: bool | None = None


@dataclass
class Queued:
    prompt: str
    at: float
    handed: Handed | None = None
    # Sensor sent it by itself (Steering), not the user.
    own: bool = False


def _ident(waiter: str) -> tuple[int, int] | None:
    started, _, process = waiter.partition("-")
    return (int(started), int(process)) if started.isdigit() and process.isdigit() else None


class Waker:
    """The waiting hooks of the sessions that are open, and the prompts on their way to them.
    Owned by `Engine`; everything here runs on its event loop."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self.waiters: dict[str, Waiter] = {}
        self.queued: dict[str, list[Queued]] = {}
        # Rings when a prompt is queued, a hook comes or goes, or a prompt is taken.
        self.bell = Bell()
        # What happened to the prompts that waited for a turn to end, by session.
        self.records: dict[str, dict[str, Any]] = {}
        # The checks under way that a session got what its hook ended with.
        self.confirming: set[asyncio.Task[None]] = set()
        # Why an agent's hooks couldn't be added to its hooks file, by agent (`sync`).
        self.errors: dict[str, str] = {}

    def reset(self) -> None:
        self.queued.clear()
        self.records.clear()
        self.bell.ring()

    def forget(self, agent_id: str) -> None:
        """The agent isn't watched any more: its hooks are told to end, and nothing waits for
        them."""
        for session in [s for s in self.waiters if split_session_key(s)[0] == agent_id]:
            del self.waiters[session]
        for session in [s for s in self.queued if split_session_key(s)[0] == agent_id]:
            del self.queued[session]
            self._settle(session, "unsent", "Its agent isn't watched any more.")
        self.bell.ring()
        self.engine.changes.ring()

    # What the interface is told ------------------------------------------------------------

    def _live(self, session: str, now: float | None = None) -> Waiter | None:
        """The session's hook, while it can be counted on: it's asking, asked a moment ago, or
        gave its agent a prompt and the turn that started is still going on."""
        waiter = self.waiters.get(session)
        if waiter is None:
            return None
        now = time.monotonic() if now is None else now
        if waiter.asking or now - waiter.seen < GONE_SECONDS:
            return waiter
        if waiter.gave is not None and (now - waiter.gave < CONFIRM_SECONDS or self.engine.working(session)):
            return waiter
        return None

    def listening(self, session: str, working: bool) -> bool:
        """Whether a prompt sent to the session now reaches it where it's open: its hook is
        waiting, and can start a turn there or will be followed by one that can."""
        waiter = self._live(session)
        if not waiter:
            return False
        agent = self.engine.agents.get(split_session_key(session)[0])
        if not agent or not selected(self.engine.settings(), agent):
            return False
        return working or agent.wakes(waiter.event, waiter.host)

    def count(self, agent_id: str) -> int:
        now = time.monotonic()
        return sum(
            1
            for session in self.waiters
            if split_session_key(session)[0] == agent_id and self._live(session, now)
        )

    def recent(self) -> list[dict[str, Any]]:
        """The prompts waiting for a turn to end, and what became of those that did in the last
        hour, as `handoff.Runs.recent` lists the runs."""
        now = time.time()
        for session, record in list(self.records.items()):
            if record["ended_at"] and now - stamp(record["ended_at"]) > KEPT_SECONDS:
                del self.records[session]
        return [dict(record) for record in self.records.values()]

    def _settle(self, session: str, status: str, detail: str = "") -> None:
        record = self.records.get(session)
        if record and record["status"] == "queued":
            record.update(status=status, detail=detail, ended_at=now_iso())
        self.engine.changes.ring()

    # Sending -------------------------------------------------------------------------------

    def _turning(self, session: str) -> bool:
        """Whether the session's agent is in a turn, or about to go on with one: Steering is
        answering its stop, or just held it."""
        steerer = self.engine.steerer
        return self.engine.working(session) or steerer.is_waiting(session) or steerer.sent_back(session)

    async def send(
        self, agent: Agent, session: str, prompt: str, *, own: bool = False
    ) -> handoff.Outcome | None:
        """A prompt for a session whose hook is waiting: handed over now when its agent is at rest,
        kept for the end of its turn otherwise. None when the session can't be reached this way
        now: it's kept for it (`hold`) if it's open all the same (`elsewhere`), and else its
        agent's own `send` is the way."""
        if not selected(self.engine.settings(), agent) or not (waiter := self._live(session)):
            return None
        await self.engine.refresh(session)
        turning = self._turning(session)
        if not turning and not agent.wakes(waiter.event, waiter.host):
            return None
        entry = Queued(prompt, time.monotonic(), own=own)
        self.queued.setdefault(session, []).append(entry)
        self.bell.ring()
        if not turning:
            deadline = entry.at + HANDOVER_SECONDS
            while self._waits(session, entry) and (left := deadline - time.monotonic()) > 0:
                await self.bell.wait(self.bell.rings, min(left, RECHECK_SECONDS))
            if handed := entry.handed:
                while handed.taken is None:
                    await self.bell.wait(self.bell.rings, RECHECK_SECONDS)
                if handed.taken:
                    return handoff.started(f"Sent to {agent.name}, which is working on it in that session.")
                return handoff.failed(f"{agent.name} didn't take it in that session. Send it again.")
            if not self._turning(session):
                # Its hook went quiet: the session closed just now.
                self._drop(session, entry)
                return None
        self._record(agent, session)
        return handoff.queued(f"Queued: {agent.name} gets it when its turn ends.")

    def _record(self, agent: Agent, session: str) -> None:
        self.records[session] = {
            "session": session,
            "agent": agent.name,
            "status": "queued",
            "detail": "",
            "started_at": now_iso(),
            "ended_at": None,
        }
        self.engine.changes.ring()

    async def elsewhere(self, agent: Agent, session: str) -> bool:
        """Whether a prompt for the session has to be kept for it: it's open somewhere, or a turn
        Sensor started in it is still going, so a second process must not run it. Only where the
        agent's sessions take a prompt through a waiting hook; another agent's `send` knows what
        to do with a session that's open."""
        return selected(self.engine.settings(), agent) and await self._open(agent, session)

    async def _open(self, agent: Agent, session: str) -> bool:
        if self.engine.handoff and self.engine.handoff.runs.running(session):
            return True
        # The agent's own record of what it has open; without one, whether the session was used
        # in the last minutes.
        held = await asyncio.to_thread(agent.held, split_session_key(session)[1])
        return self.engine.active(session) if held is None else held

    def hold(self, agent: Agent, session: str, prompt: str, *, own: bool = False) -> handoff.Outcome:
        """Keeps a prompt for a session that's open with no hook to take it now: the hook its
        agent starts at its next stop does, or its agent runs it once the session has closed
        (`sweep`)."""
        self.queued.setdefault(session, []).append(Queued(prompt, time.monotonic(), own=own))
        self._record(agent, session)
        self.bell.ring()
        return handoff.queued(f"Queued: {agent.name} gets it as soon as that session can take it.")

    def _waits(self, session: str, entry: Queued) -> bool:
        return any(item is entry for item in self.queued.get(session, []))

    def _drop(self, session: str, entry: Queued) -> None:
        kept = [item for item in self.queued.get(session, []) if item is not entry]
        if kept:
            self.queued[session] = kept
        else:
            self.queued.pop(session, None)

    async def sweep(self) -> None:
        """Forgets the hooks that stopped asking, and sees to the prompts no hook waits for: one
        whose session has closed is run by the session's agent without a window, and one whose
        session stays open with nothing to take it is let go after `HOLD_SECONDS`."""
        now = time.monotonic()
        gone = {session: waiter for session, waiter in self.waiters.items() if not self._live(session, now)}
        for session in gone:
            del self.waiters[session]
        if gone:
            self.engine.changes.ring()
        for session, entries in list(self.queued.items()):
            if session in self.waiters:
                continue
            agent = self.engine.agents.get(split_session_key(session)[0])
            # A hook the agent stopped went with its session; another may be a moment away.
            stopped = session in gone and gone[session].left
            if agent and not stopped and now - max(entry.at for entry in entries) < GONE_SECONDS:
                continue
            if agent and await self._open(agent, session):
                # A hook that only ended (it waits a day at most) is followed by the hook of the
                # turn's stop: as long as the agent works, and a while for one at rest.
                if self.engine.working(session) or now - min(entry.at for entry in entries) < HOLD_SECONDS:
                    continue
                self.queued.pop(session, None)
                self._settle(
                    session,
                    "unsent",
                    f"That session is open, and takes a prompt only after {agent.name}'s next reply.",
                )
                continue
            # Asked again: finding out whether it's open let other work run.
            if session in self.waiters or not (entries := self.queued.pop(session, [])):
                continue
            prompts = "\n\n---\n\n".join(entry.prompt for entry in entries)
            own = all(entry.own for entry in entries)
            outcome = (
                await self.engine.resume(session, prompts, own=own)
                if agent
                else handoff.failed("Its agent is gone.")
            )
            if outcome["status"] == "failed":
                self._settle(session, "unsent", outcome["detail"])
            else:
                # The run that carries it is listed from here on (`handoff.Runs`).
                self.records.pop(session, None)
                self.engine.changes.ring()

    # The hook ------------------------------------------------------------------------------

    def _moved_on(self, session: str, ident: tuple[int, int], owner: str) -> bool:
        """Whether the process that started this hook has since started one for another session:
        that is the session it has open now (after `/clear`, or `/resume`)."""
        return bool(owner) and any(
            other != session and waiter.owner == owner and waiter.ident > ident
            for other, waiter in self.waiters.items()
        )

    async def wait(
        self, agent_id: str, payload: dict[str, Any], *, waiter: str, host: str, owner: str = ""
    ) -> Answer:
        """One request of a waiting hook: held until there's a prompt its session's agent can
        take, `POLL_SECONDS` at most."""
        agent = self.engine.agents.get(agent_id)
        session_id, event = payload.get("session_id"), payload.get("hook_event_name")
        ident = _ident(waiter)
        if not agent or not selected(self.engine.settings(), agent) or ident is None:
            return STAND_DOWN
        if not isinstance(session_id, str) or not handoff.SESSION_ID.match(session_id):
            return STAND_DOWN
        if event not in agent.wake_events:
            return STAND_DOWN
        session = session_key(agent_id, session_id)
        current = self.waiters.get(session)
        if current is None or ident > current.ident:
            if self._moved_on(session, ident, owner):
                return STAND_DOWN
            current = Waiter(ident, str(event), host, time.monotonic(), owner=owner)
            self.waiters[session] = current
            # A process has one session open: the hooks it started for another before are done.
            for other, older in list(self.waiters.items()):
                if other != session and owner and older.owner == owner and older.ident < ident:
                    del self.waiters[other]
            # An older hook of the session leaves, and the interface knows the session listens.
            self.bell.ring()
            self.engine.changes.ring()
        elif ident < current.ident:
            return STAND_DOWN
        current.asking += 1
        left = False
        try:
            deadline = time.monotonic() + POLL_SECONDS
            while True:
                seen = self.bell.rings
                if self.waiters.get(session) is not current or not selected(self.engine.settings(), agent):
                    return STAND_DOWN
                if text := await self._take(agent, session, current):
                    return (200, text)
                if (remaining := deadline - time.monotonic()) <= 0 or self.bell.closed:
                    return NOTHING
                await self.bell.wait(
                    seen, min(remaining, RECHECK_SECONDS) if session in self.queued else remaining
                )
        except asyncio.CancelledError:
            # The request ended from the hook's side: Claude Code stops a session's hooks with it.
            left = True
            raise
        finally:
            current.asking -= 1
            current.seen = time.monotonic()
            if left and not current.asking:
                current.left = True
                current.seen -= GONE_SECONDS - LEFT_SECONDS

    async def _take(self, agent: Agent, session: str, waiter: Waiter) -> str:
        """The prompts waiting for the session, once its agent is at rest and this hook can start
        a turn there; nothing until then."""
        if session not in self.queued or not agent.wakes(waiter.event, waiter.host):
            return ""
        await self.engine.refresh(session)
        if self._turning(session) or self.engine.quiet(session) < SETTLE_SECONDS:
            return ""
        # Asked again: the read above let other work run.
        entries = self.queued.pop(session, [])
        if not entries:
            return ""
        prompts = [entry.prompt for entry in entries]
        own = all(entry.own for entry in entries)
        handed = Handed(sent_text(message(prompts, own)), time.monotonic())
        for entry in entries:
            entry.handed = handed
        waiter.gave = handed.at
        check = asyncio.ensure_future(self._confirm(session, waiter, handed))
        self.confirming.add(check)
        check.add_done_callback(self.confirming.discard)
        self.bell.ring()
        return message(prompts, own)

    async def _confirm(self, session: str, waiter: Waiter, handed: Handed) -> None:
        """Whether the session's agent was given what its hook ended with: its file says so
        within a moment, as the request of a new turn. A hook that outlived its session ends
        with the prompt all the same, and nobody reads it."""
        deadline = handed.at + CONFIRM_SECONDS
        while handed.taken is None:
            await self.engine.refresh(session)
            main = self.engine.main_stream(session)
            if main is None or any(text.startswith(handed.text[:KNOWN_BY]) for text in main.ctx.opened):
                handed.taken = True
            elif time.monotonic() >= deadline:
                handed.taken = False
            else:
                await asyncio.sleep(0.3)
        if handed.taken:
            self._settle(session, "sent")
        else:
            waiter.gave = None
            self._settle(session, "unsent", "That session didn't take it.")
        self.bell.ring()
