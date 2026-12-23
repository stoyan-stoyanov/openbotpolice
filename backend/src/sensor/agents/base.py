"""What Sensor needs to know about a coding agent to watch it, review it and send it a prompt.

One subclass per agent. Parsing depends only on the agent's format, so it's on the class; finding
sessions, naming them and sending to them are on an instance made with the folder Sensor reads.
See docs/agent-adapters.md.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

from .. import handoff
from ..files import Found
from ..transcripts import Context, Event


class Agent:
    # How the API names it, how people do, and the short form on an issue's tag.
    id: ClassVar[str]
    name: ClassVar[str]
    tag: ClassVar[str]
    # Text a line holds when it can open or end a turn: reading backwards skips the rest unparsed.
    turn_marks: ClassVar[tuple[str, ...]] = ()
    # The hook events Sensor answers for it, when the agent's hooks call Sensor.
    hook_events: ClassVar[tuple[str, ...]] = ()
    # Before per-agent switches, only agents marked here were covered by the old setting.
    legacy_steering: ClassVar[bool] = False
    hook_approval: ClassVar[str] = ""
    # Send into a session that's open (`wake.py`): the hook events a waiting hook is added for,
    # what its entry holds besides its command, and the variable of the hook's environment that
    # says what runs the session, with its values where a person has the session open in a window
    # of the agent's own. Anywhere else the hook waits only where a tool that runs the agent keeps
    # the session open: the agent's command line then holds one spelling of each group here.
    wake_events: ClassVar[tuple[str, ...]] = ()
    wake_entry: ClassVar[dict[str, Any]] = {}
    wake_hosts: ClassVar[tuple[str, tuple[str, ...]]] = ("", ())
    wake_kept: ClassVar[tuple[tuple[str, ...], ...]] = ()
    # What a hook's input holds, all of it, when its event came in the middle of a session: the
    # hook that waits there already is the one to keep, and the new one ends.
    wake_again: ClassVar[tuple[str, ...]] = ()

    def __init__(self, root: Path | None = None):
        # The folder its sessions are read from: `home()`, unless a test gives another. Only the
        # sessions: an agent's other files (its settings, an index) are where the agent keeps them.
        self.root = root or self.home()

    def info(self) -> dict[str, Any]:
        """What the API says about it: the interface takes its names and behaviour from here."""
        return {
            "id": self.id,
            "name": self.name,
            "tag": self.tag,
            "folder": str(self.root),
            "found": self.root.is_dir(),
            "steerable": self.hooks_file() is not None,
        }

    # Where it keeps sessions ---------------------------------------------------------------

    @classmethod
    def home(cls) -> Path:
        """The folder the agent writes its sessions to, honouring its own variables."""
        raise NotImplementedError

    def discover(self) -> list[Found]:
        """Every session file there now."""
        raise NotImplementedError

    @classmethod
    def repository_of(cls, folder: str) -> str | None:
        """The repository of one of the agent's own worktrees that's gone from disk."""
        return None

    @classmethod
    def worktree(cls, folder: str) -> tuple[str, str, str] | None:
        """For a folder in a worktree the agent made, whose path names its repository: the
        repository, the worktree's name, and the folder's path inside the worktree."""
        return None

    # Reading -------------------------------------------------------------------------------

    @classmethod
    def parse(cls, record: dict[str, Any], ctx: Context) -> list[Event]:
        """One record's events."""
        raise NotImplementedError

    @classmethod
    def finish(cls, ctx: Context, at: str = "") -> list[Event]:
        """What a record held back until the lines read so far were all parsed."""
        return []

    @classmethod
    def parse_lines(cls, lines: list[str], ctx: Context) -> list[Event]:
        """Events from complete lines of one file, in order. A line that isn't JSON, or is nested
        too deep to parse, is skipped."""
        events: list[Event] = []
        last = ""
        for line in lines:
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                last = str(record.get("timestamp") or last)
                events += cls.parse(record, ctx)
        return events + cls.finish(ctx, last)

    @classmethod
    def probe(cls, line: str, ctx: Context) -> set[str]:
        """The kinds of event one line holds, read as inside a turn: a user's message reads as
        `added`, the turn's end as `end`. `ctx` says what the file is; it isn't changed."""
        if not any(mark in line for mark in cls.turn_marks):
            return set()
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            return set()
        if not isinstance(record, dict):
            return set()
        scratch = Context(helper=ctx.helper, items=ctx.items, turn_open=True)
        return {event.kind for event in cls.parse(record, scratch) + cls.finish(scratch)}

    # Naming --------------------------------------------------------------------------------

    def identify(self, ctx: Context) -> tuple[str, bool] | None:
        """The session a file belongs to and whether it's a helper's, once its lines say more than
        its place on disk did."""
        return None

    def title(self, ctx: Context) -> str:
        """A name the agent keeps for the session outside its file."""
        return ""

    def entrypoint(self, path: str, ctx: Context) -> str:
        """What runs the session: the agent's app, or a command."""
        return ctx.entrypoint

    # Sending and steering ------------------------------------------------------------------

    def send(self, send: handoff.Send) -> handoff.Outcome:
        """The prompt, into the session. Runs in a worker thread and may wait on processes."""
        return handoff.failed(f"Open Bot Police can't send to {self.name} yet.")

    def held(self, session_id: str) -> bool | None:
        """Whether a program has the session open now, as the agent's own records say; None when
        they don't say. Runs in a worker thread."""
        return None

    def hooks_file(self) -> Path | None:
        """Where Steering adds Sensor's JSON hooks, or None when unsupported."""
        return None

    @classmethod
    def wakes(cls, event: str, host: str) -> bool:
        """Whether a waiting hook that `event` started, in a session `host` runs, starts a turn
        there when it ends with a prompt."""
        return False

    @classmethod
    def hook_answer(cls, event: str, text: str) -> dict[str, Any]:
        """What the agent's hook gets back for `event`, carrying `text`."""
        raise NotImplementedError
