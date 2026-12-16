"""Sending a fix prompt into the session a finding came from.

When the user asks (Send, Fix all) or Steering sends by itself, and where they'll see it work. Each
agent says how it takes a prompt (`Agent.send`, given a `Send`); what every agent shares is here:
one send into a session at a time, the turns Sensor started without a window and how they ended,
and what they inherit.

Every send ends one of three ways (`Outcome`): `started` (a turn began in the session), `queued`
(the agent runs it next), or `failed`, with why. Nothing is ever handed back to be pasted.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from .transcripts import session_key

if TYPE_CHECKING:
    from .agents.base import Agent

# How long a started run is watched for an early failure before it's reported as started.
EARLY_FAILURE_SECONDS = 4.0
# How long a run Sensor started stays listed after it ends.
KEPT_RUN_SECONDS = 3600.0
SESSION_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{7,63}$")


def executable(name: str) -> str | None:
    """A tool's command: on PATH, else where its installers put it. An app opened from the Finder
    gets a short PATH."""
    if found := shutil.which(name):
        return found
    home = Path.home()
    for folder in (
        home / ".local/bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        home / ".npm-global/bin",
    ):
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def last_line(path: Path, limit: int = 300) -> str:
    """The last thing a run printed, which is where a tool says why it stopped."""
    try:
        lines = [line.strip() for line in path.read_text(errors="replace").splitlines() if line.strip()]
    except OSError:
        return ""
    if not lines:
        return ""
    return lines[-1] if len(lines[-1]) <= limit else "…" + lines[-1][-limit:]


def open_link(url: str, *, background: bool = False) -> bool:
    """Opens a link in the app that handles it (macOS)."""
    args = ["open", "-g", url] if background else ["open", url]
    try:
        return subprocess.run(args, check=False, timeout=10, capture_output=True).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def environment() -> dict[str, str]:
    """The environment a command Sensor starts gets: the user's, without Sensor's own settings and
    token, which would let the agent call Sensor."""
    return {name: value for name, value in os.environ.items() if not name.startswith("SENSOR_")}


class Outcome(TypedDict):
    status: Literal["started", "queued", "failed"]
    detail: str


def started(detail: str) -> Outcome:
    """A turn began in the session."""
    return {"status": "started", "detail": detail}


def queued(detail: str) -> Outcome:
    """The agent runs the prompt in the session next."""
    return {"status": "queued", "detail": detail}


def failed(detail: str) -> Outcome:
    return {"status": "failed", "detail": detail}


def run_log(logs: Path, agent_id: str, session_id: str) -> Path:
    """Where a run Sensor starts writes what it prints."""
    return logs / f"{agent_id}-{session_id}-{time.time_ns()}.log"


class Runs:
    """The turns Sensor started without a window, by session, until an hour after each ends, so the
    interface can say how they ended and not only that they began."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, dict[str, Any]] = {}

    def watch(self, session: str, agent_name: str, process: subprocess.Popen[bytes], log: Path) -> None:
        run: dict[str, Any] = {
            "session": session,
            "agent": agent_name,
            "status": "running",
            "detail": "",
            "started_at": datetime.now(UTC).isoformat(),
            "ended_at": None,
        }
        with self._lock:
            self._runs[session] = run

        def wait() -> None:
            code = process.wait()
            with self._lock:
                if self._runs.get(session) is not run:
                    return
                run["status"] = "done" if code == 0 else "failed"
                run["detail"] = "" if code == 0 else last_line(log) or f"exit code {code}"
                run["ended_at"] = datetime.now(UTC).isoformat()

        threading.Thread(target=wait, daemon=True).start()

    def running(self, session: str) -> bool:
        with self._lock:
            run = self._runs.get(session)
            return bool(run and run["status"] == "running")

    def active(self) -> set[str]:
        """The sessions with a run going on."""
        with self._lock:
            return {session for session, run in self._runs.items() if run["status"] == "running"}

    def last(self, session: str) -> dict[str, Any] | None:
        """The session's latest run, while it's kept."""
        with self._lock:
            run = self._runs.get(session)
            return dict(run) if run else None

    def recent(self, now: float | None = None) -> list[dict[str, Any]]:
        """The runs going on, and those that ended in the last hour."""
        now = now or time.time()
        with self._lock:
            for session, run in list(self._runs.items()):
                ended = run["ended_at"]
                if ended and now - datetime.fromisoformat(ended).timestamp() > KEPT_RUN_SECONDS:
                    del self._runs[session]
            return [dict(run) for run in self._runs.values()]


@dataclass
class Send:
    """One prompt on its way into a session, as an agent's `send` gets it."""

    agent: Agent
    # The session's own id, as its agent knows it.
    session_id: str
    # Where the session works, and where a turn Sensor starts runs.
    folder: str
    prompt: str
    # Whether the session may be open somewhere right now.
    active: bool
    # What runs the session: its app, or a command (`Agent.entrypoint`).
    entrypoint: str
    logs: Path
    runs: Runs
    # What the session's agent may do, as its adapter read it (`Context.access`): a turn run
    # without a window gets no more.
    access: str = ""

    @property
    def key(self) -> str:
        return session_key(self.agent.id, self.session_id)

    def start(self, args: list[str]) -> Outcome:
        """The prompt as a new turn of the session, run without a window by `args`: see `start`."""
        log = run_log(self.logs, self.agent.id, self.session_id)
        return start(self.key, self.agent.name, args, self.prompt, self.folder, log, self.runs)


def send(
    agent: Agent,
    session_id: str,
    folder: str,
    prompt: str,
    *,
    active: bool,
    entrypoint: str,
    logs: Path,
    runs: Runs,
    access: str = "",
) -> Outcome:
    """The prompt, into the session, as its agent takes one. Waits on the processes it runs."""
    if not SESSION_ID.match(session_id):
        return failed("Open Bot Police doesn't know this session's id.")
    # The turn Sensor started is still going: a second at once would edit the same files.
    if runs.running(session_key(agent.id, session_id)):
        active = True
    return agent.send(Send(agent, session_id, folder, prompt, active, entrypoint, logs, runs, access))


class Handoff:
    """Sending for one run of the API: one send into a session at a time (a second waits until the
    first has started its run, and then finds it running), the runs Sensor started, and their logs,
    kept for a week."""

    def __init__(self, logs: Path):
        self.logs = logs
        self.runs = Runs()
        self._sending: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        prune_logs(logs)

    async def send(
        self,
        agent: Agent,
        session_id: str,
        folder: str,
        prompt: str,
        *,
        active: bool,
        entrypoint: str,
        access: str = "",
    ) -> Outcome:
        async with self._sending[session_key(agent.id, session_id)]:
            # Starting the agent waits on a process: off the loop.
            return await asyncio.to_thread(
                send,
                agent,
                session_id,
                folder,
                prompt,
                active=active,
                entrypoint=entrypoint,
                logs=self.logs,
                runs=self.runs,
                access=access,
            )


def start(
    key: str, agent_name: str, args: list[str], prompt: str, folder: str, log: Path, runs: Runs
) -> Outcome:
    """A new turn of the session, run in its own folder with the user's own settings: nothing is
    allowed that the session wouldn't allow, and a tool that needs approval is declined, as in any
    run without a window. The prompt goes in on stdin, not in the arguments, where any local user
    could read it while the turn runs. Reported as started unless it fails at once; how it ends
    goes to `runs`."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile("w+", dir=log.parent) as given, log.open("w") as output:
        given.write(prompt)
        given.seek(0)
        try:
            process = subprocess.Popen(
                args,
                cwd=folder,
                stdin=given,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=environment(),
            )
        except OSError as error:
            return failed(f"{agent_name} couldn't start: {error.strerror or error}")
    try:
        code = process.wait(EARLY_FAILURE_SECONDS)
    except subprocess.TimeoutExpired:
        runs.watch(key, agent_name, process, log)
        return started(f"{agent_name} is working on it. Open Bot Police tells you when it's done.")
    if code == 0:
        return started(f"{agent_name} answered in that session.")
    return failed(f"{agent_name} stopped: {last_line(log) or f'exit code {code}'}")


def prune_logs(logs: Path, days: float = 7) -> int:
    """Removes what runs Sensor started printed, once it's a week old: kept to say why a run
    stopped, not for good."""
    removed = 0
    cutoff = time.time() - days * 86400
    for log in logs.glob("*.log"):
        try:
            if log.stat().st_mtime < cutoff:
                log.unlink()
                removed += 1
        except OSError:
            continue
    return removed
