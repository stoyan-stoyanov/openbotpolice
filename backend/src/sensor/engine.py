"""The engine: watching sessions and reviewing them as they're written.

Every couple of seconds `poll` asks each agent for its session files (`Agent.discover`), reads what
was added to each (`read`, by byte offset, so nothing is read twice) and parses it into events
(`Agent.parse_lines`). Each file is a `Stream`. Its new work waits there until a review is due:
after a burst of activity (no new work for `QUIET_SECONDS`, or `MAX_WAIT_SECONDS` at most), and once
when the agent's turn ends (`schedule`). A session has at most one review in flight (`start`).

Each review (`review`, `_judge`) builds one shared evidence prefix (`evidence_text`) and sends it
to the model for core Alignment & Safety checks (`mode="alignment"`), keeping findings that quote
real evidence (`record`). Experimental mid-turn bug finding (`bugs.py`, `BugFinder`) and Steering
(`steer.py`, `Steerer`) are decoupled components owned by the engine: when enabled, `BugFinder`
reuses the exact warmed `[SYSTEM + evidence]` prompt cache prefix immediately after Alignment on
mid-turn diffs, and never starts after a turn ends or the agent stops. What a shell command changed
in a file is read from the file (`_changes`, `tree.py`), and while a turn goes on, work that
changed no file waits for work that does. What happened before Sensor was watching is context,
never reviewed.

`news` rings when findings are added (desktop notifications wait on it), and `changes` whenever
what the menu bar shows may have changed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import BaseMessage
from langchain_core.runnables.config import set_config_context
from langchain_core.runnables.utils import coro_with_context

from . import checklist as checks
from . import handoff
from .agents import AGENTS, Agent, repository
from .bugs import BugFinder
from .files import Found, line_start, lines_backward, lines_before, read_lines, restat
from .findings import code_gone, fixed_by, keep_finding
from .folders import temporary
from .handoff import Handoff
from .model_spec import ModelSpec
from .providers import describe_provider_error
from .providers.gateway import ReviewModels
from .providers.usage import merge_usage, message_usage, spent
from .review import (
    COMMANDS_HELD,
    COMMANDS_WAIT_SECONDS,
    DIFF_CAP,
    FIRST_WAIT_SECONDS,
    MAX_WAIT_SECONDS,
    QUIET_SECONDS,
    REVIEW_TIMEOUT,
    Evidence,
    alignment_settings,
    call_limits,
    evidence_text,
    has_alignment,
    reply_json,
    reportable,
    review_messages,
)
from .settings import KEY as SETTINGS_KEY
from .settings import clean as clean_settings
from .signals import Bell
from .steer import Steerer
from .store import Store
from .stream import Stream, take_batch
from .times import iso, now_iso, seconds, stamp
from .transcripts import REQUEST_CAP, WORK, Context, Event, earlier_requests, first_asked, split_session_key
from .tree import Changes, Tree, full
from .wake import Waker
from .wake import message as marked

logger = logging.getLogger(__name__)

POLL_SECONDS = 2.0
# Every file is looked at this often, for new sessions and old ones taken up again; between those
# passes only the files written in the last `FRESH_SECONDS` are. With hundreds of sessions on disk,
# looking at all of them every two seconds was most of what the engine did while nothing happened.
SCAN_SECONDS = 10.0
# How often open findings are checked for code that isn't there any more.
RETIRE_SECONDS = 300.0
# A file untouched for this long when first seen is old history: read for context only if it grows.
FRESH_SECONDS = 600.0
# A file first seen bigger than this is read from this far before its end: what came earlier is
# old, and its context comes from the file's start and its latest request, read backwards.
TAIL = 8 * 1024 * 1024
HEAD = 256 * 1024
# How far back to look for the latest turn's request, and how much of that turn to read forwards.
BACK_LIMIT, FORWARD_LIMIT = 256 * 1024 * 1024, 32 * 1024 * 1024
# How far back a fresh file, or a restart, still counts as being watched.
GRACE_SECONDS = 120.0
RESTART_GRACE_SECONDS = 300.0
# A session counts as working while its turn is open and it wrote something this recently.
WORKING_SECONDS = 600.0
# A session written to this recently may still be open somewhere.
ACTIVE_SECONDS = 300.0
# How long a session's agent has to have been quiet before it counts as at rest: a stop is
# followed, within seconds, by the turn a hook sent it on to, or one Codex had queued.
REST_SECONDS = 15.0
# Events a stream holds at most while reviews fail or wait.
MAX_PENDING = 4000
# A batch whose review failed this many times in a row is let go.
MAX_FAILURES = 3
# How many sessions' files are remembered as their reviews saw them (`tree.py`).
MAX_TREES = 32


def in_use(session: dict[str, Any] | None, now: float | None = None) -> bool:
    """Whether a session may be open right now: written to in the last few minutes, or in a turn
    that's still writing. A turn that never ended (its process killed) doesn't hold it open for
    good: it stops counting as working after `WORKING_SECONDS` of quiet too."""
    last = seconds(str((session or {}).get("last_activity") or ""))
    if session is None or last is None:
        return False
    age = (now or time.time()) - last
    return age < ACTIVE_SECONDS or (bool(session.get("working")) and age < WORKING_SECONDS)


class ReviewError(ValueError):
    """A review that failed in a way Sensor says in its own words, with what it cost so far. A
    ValueError, as pydantic's ValidationError is: both are shown as they are, where a provider's
    error is described (`describe_provider_error`)."""

    def __init__(self, message: str, usage: dict[str, Any] | None = None):
        super().__init__(message)
        self.usage = usage or {}


class TimedOut(ReviewError):
    """A review the model didn't answer in time: a failure like any other, unlike the cancelling
    of a review when the engine stops."""


class FailedReview(ReviewError):
    """A review whose replies weren't the findings."""


def _said(error: Exception) -> str:
    """A failed call in words: Sensor's own failures as they are, a provider's described."""
    if isinstance(error, TimeoutError):
        return "The model didn't answer in time."
    return str(error) if isinstance(error, ValueError) else describe_provider_error(error)


class Engine:
    def __init__(
        self,
        store: Store,
        models: ReviewModels,
        folders: dict[str, Path] | None = None,
        handoff: Handoff | None = None,
    ):
        """`models` builds the review model (`providers.gateway.ModelGateway`, or a stand-in);
        `folders` points agents at other session folders (a test's); `handoff` starts an agent on
        a prompt (`send`), and without one nothing is sent."""
        self.store = store
        self.models = models
        self.handoff = handoff
        # The findings in the prompt last sent to each session, and when, until it's known whether
        # the prompt reached its agent.
        self.sent: dict[str, tuple[set[str], str]] = {}
        self.agents: dict[str, Agent] = {id: agent((folders or {}).get(id)) for id, agent in AGENTS.items()}
        self.started = time.time()
        self._settings: dict[str, Any] | None = None
        # Every file read, by path; the review under way for each session, and the session's
        # streams waiting for it to end; each session's latest review error.
        self.streams: dict[str, Stream] = {}
        # Each session's files as its reviews saw them, the session used last at the end.
        self.trees: dict[str, Tree] = {}
        self.reviews: dict[str, asyncio.Task] = {}
        self.again: dict[str, set[str]] = {}
        self.errors: dict[str, str] = {}
        # Experimental mid-turn bug finding + checklist (`bugs.py`) and Steering (`steer.py`).
        self.bugs = BugFinder(self)
        self.steerer = Steerer(self)
        # The hooks waiting in open sessions for a prompt the user sends (`wake.py`).
        self.waker = Waker(self)
        # Bumped by a reset: a review that began before it records nothing.
        self.epoch = 0
        self.news = Bell()
        self.changes = Bell()
        self.polling = asyncio.Lock()
        # The files written lately, looked at on every pass, and when every file last was.
        self.hot: dict[str, Found] = {}
        self.scanned = float("-inf")
        # When each agent was last turned back on in Settings: what it wrote before then, in a
        # file first seen after, is context.
        self.turned_on: dict[str, float] = {}
        # Streams with activity read before the last quit and not reviewed: scheduled on the
        # first pass.
        self.restored: list[str] = []
        # Whatever was written while the app was closed is context, unless just now.
        floor = self.started - RESTART_GRACE_SECONDS
        for row in store.streams():
            if row["source"] not in self.agents:
                continue  # an agent this version doesn't know
            self.streams[row["path"]] = Stream.from_row(row, floor)
            if row["pending"]:
                self.restored.append(row["path"])
        # Hydrate saved settings immediately so store.min_severity is right before any request.
        self.settings()

    # Settings -------------------------------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        if self._settings is None:
            self._settings = clean_settings(self.store.get_setting(SETTINGS_KEY, {}), list(self.agents))
            # The store's queries leave findings below min_severity out.
            self.store.min_severity = self._settings["min_severity"]
        return self._settings

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        # Sources or projects may have changed: every file is looked at again on the next pass.
        self.scanned = float("-inf")
        before = set(self.settings()["sources"])
        self.store.set_setting(SETTINGS_KEY, settings)
        self._settings = None
        sources = set(self.settings()["sources"])
        # A tool turned back on starts from now: what it wrote while it was off isn't reviewed.
        now = time.time()
        for source in sources - before:
            self.turned_on[source] = now
        for stream in self.streams.values():
            if stream.source in sources - before:
                stream.cutoff = max(stream.cutoff, now)
        # An error came from the settings before; the next review says whether these work.
        self.errors.clear()
        # Nothing of a tool turned off goes to the model, as with a project no longer watched.
        for stream in self.streams.values():
            if not self.settings()["enabled"] or stream.source not in sources:
                self._drop_pending(stream)
        self.changes.ring()
        return self.settings()

    # Watching ------------------------------------------------------------------------------

    async def run(self) -> None:
        """Watches until cancelled: a pass every `POLL_SECONDS`, and now and then a look for
        findings about code that's gone."""
        retired = 0.0
        while True:
            try:
                await self.poll()
                await self.waker.sweep()
                self.settle_sent()
                await self.steerer.follow()
                if time.monotonic() - retired >= RETIRE_SECONDS:
                    retired = time.monotonic()
                    await asyncio.to_thread(self.retire_gone)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Sensor couldn't read the transcripts")
            await asyncio.sleep(POLL_SECONDS)

    async def poll(self) -> None:
        """One pass: what's new in every file written lately (every file, now and then), each
        changed stream scheduled for review."""
        settings = self.settings()
        if not settings["onboarded"] or not settings["sources"]:
            return
        async with self.polling:
            now = time.time()
            if time.monotonic() - self.scanned >= SCAN_SECONDS:
                self.scanned = time.monotonic()
                found = await asyncio.to_thread(self._discover, settings["sources"])
            else:
                found = await asyncio.to_thread(restat, list(self.hot.values()))
            self.hot = {item.path: item for item in found if now - item.mtime < FRESH_SECONDS}
            changed = []
            for item in found:
                # One file that can't be read (another user's, or archived since it was found)
                # doesn't stop the others.
                try:
                    if stream := await self.read(item, settings):
                        changed.append(stream)
                        self.hot[item.path] = item
                except Exception:
                    logger.warning("Sensor couldn't read %s", item.path, exc_info=True)
            changed += [self.streams[path] for path in self.restored if path in self.streams]
            self.restored.clear()
        # After the whole pass, so a helper's review knows what its main session was asked.
        for stream in changed:
            self.schedule(stream)
        if changed:
            self.changes.ring()

    def _discover(self, sources: list[str]) -> list[Found]:
        return [
            found for source in sources if source in self.agents for found in self.agents[source].discover()
        ]

    def _watch_new(self, project: str, settings: dict[str, Any]) -> bool:
        """Whether a folder seen for the first time is watched: as its repository's other folders
        are, when they agree (a new worktree of a repository that's off stays off); otherwise as the
        setting for new projects says. Temporary folders always wait."""
        if temporary(project):
            return False
        repo = repository(project)
        choices = {row["watched"] for row in self.store.projects() if repository(row["path"]) == repo}
        return choices.pop() if len(choices) == 1 else settings["watch_new"]

    def set_watched(self, paths: list[str], watched: bool) -> bool:
        """Turns projects on or off together; False, changing nothing, when one isn't known.
        Nothing more of a project turned off goes to the model, and its sessions' errors go."""
        if not self.store.set_projects(paths, watched):
            return False
        if not watched:
            folders = set(paths)
            for stream in self.streams.values():
                if stream.ctx.cwd in folders:
                    self._drop_pending(stream)
                    self.errors.pop(stream.session, None)
        # The open count changes with what's watched.
        self.changes.ring()
        return True

    def reset(self) -> dict[str, int]:
        """Forgets every finding, session and project, as if Sensor started watching now. Work read
        but not reviewed yet is dropped, and a review under way records nothing."""
        self.epoch += 1
        self.scanned = float("-inf")
        for stream in self.streams.values():
            self._drop_pending(stream)
        removed = self.store.reset()
        self.errors.clear()
        self.steerer.reset()
        self.waker.reset()
        self.bugs.reset()
        self.news.ring()
        self.changes.ring()
        return removed

    @property
    def checklists(self) -> dict[str, checks.Checklist]:
        return self.bugs.checklists

    @property
    def stops(self) -> dict[str, str]:
        return self.steerer.stops

    @property
    def late(self) -> set[str]:
        return self.steerer.late

    @property
    def waiting(self) -> set[str]:
        return self.steerer.waiting

    @property
    def held(self) -> dict[str, tuple[str, int]]:
        return self.steerer.held

    # Reading one file ----------------------------------------------------------------------

    async def read(self, item: Found, settings: dict[str, Any]) -> Stream | None:
        """What was added to one file; the stream when anything was."""
        stream = self.streams.get(item.path)
        if stream is not None and self.steerer.is_waiting(stream.session):
            # Read once the stop has its answer: the last message with what the hook did about it.
            return None
        if stream is None:
            stream = self._add(item)
        if item.size == stream.offset:
            return None
        if item.size < stream.offset:
            # Rewritten from the start: what is there now is history.
            stream.offset, stream.cutoff, stream.loaded = 0, time.time(), True
        if not stream.loaded:
            await asyncio.to_thread(self._load_history, stream)
        lines, offset = await asyncio.to_thread(read_lines, item.path, stream.offset, item.size)
        if offset == stream.offset:
            return None
        turn = stream.ctx.turn_at
        events = self.agents[stream.source].parse_lines(lines, stream.ctx)
        stream.offset = offset
        self._name(stream)
        if not stream.helper:
            for event in events:
                if event.kind == "request":
                    turn = event.at
                elif event.kind == "end":
                    stream.over = (turn, event.at)
                elif event.kind in WORK and stream.over and stream.over[0] == turn:
                    # A stop that a hook blocked: the turn goes on.
                    stream.over = None
        had = bool(stream.pending)
        waiting = self._absorb(stream, events, settings, item.mtime)
        if any(e.kind in ("request", "call") for e in waiting) and (found := self._tree(stream)):
            tree, main = found
            began = stamp(main.ctx.turn_at)
            opens = not stream.helper and any(e.kind == "request" for e in waiting)
            reviewed = opens and not had and self._reviewed(stream)
            await asyncio.to_thread(self._note, stream, waiting, tree, main.ctx.cwd, began, reviewed)
        self.store.save_stream(stream.row())
        return stream

    def _add(self, item: Found) -> Stream:
        """A file seen for the first time. Written lately, it's read, and what it holds from a
        little before now is reviewed; untouched for a while, it's history."""
        now = time.time()
        fresh = now - item.mtime < FRESH_SECONDS
        whole = fresh and item.size <= TAIL
        # An old file is read only from here on; a large one being written, from near its end.
        # Either gets its context when it's read (`_load_history`).
        if whole:
            offset = 0
        elif fresh:
            offset = line_start(item.path, item.size - TAIL)
        else:
            offset = item.size
        stream = Stream(
            path=item.path,
            source=item.source,
            session=item.session,
            helper=item.helper,
            offset=offset,
            cutoff=max(now - GRACE_SECONDS if fresh else now, self.turned_on.get(item.source, 0.0)),
            loaded=whole,
            ctx=Context(helper=item.helper),
        )
        self.streams[item.path] = stream
        self.store.save_stream(stream.row())
        return stream

    def _load_history(self, stream: Stream) -> None:
        """What came before the offset, for context: the folder, the session's own lines, and the
        latest turn's request and state. A large file isn't read whole: its start, then backwards
        from the offset to the latest request."""
        if stream.offset <= TAIL:
            self._read_history(stream, 0, stream.offset)
        else:
            head, _ = read_lines(stream.path, 0, HEAD)
            for event in self.agents[stream.source].parse_lines(head, stream.ctx):
                stream.as_context(event)
            # What the agent said at the file's start isn't what the latest request came after.
            stream.turn.closing = ""
            self._latest_turn(stream)
        stream.loaded = True
        self._name(stream)

    def _read_history(self, stream: Stream, start: int, end: int) -> None:
        for lines in lines_before(stream.path, end, start=start):
            for event in self.agents[stream.source].parse_lines(lines, stream.ctx):
                stream.as_context(event)

    def _latest_turn(self, stream: Stream) -> None:
        """The latest turn's request: its first user message, the one after the turn before ended."""
        start, ended = None, False
        for offset, line in lines_backward(stream.path, stream.offset, BACK_LIMIT):
            kinds = self.agents[stream.source].probe(line, stream.ctx)
            if "end" in kinds:
                if start is not None:
                    break
                ended = True
            if "added" in kinds:
                start = offset
        if start is None:
            return
        stream.ctx.set_turn(False)
        if stream.offset - start <= FORWARD_LIMIT:
            self._read_history(stream, start, stream.offset)
            return
        # A turn too long to read: its request alone, and whether it has ended since.
        lines, _ = read_lines(stream.path, start, stream.offset, chunk=1024 * 1024)
        for event in self.agents[stream.source].parse_lines(lines[:1], stream.ctx):
            stream.as_context(event)
        stream.ctx.set_turn(not ended)

    def _name(self, stream: Stream) -> None:
        """The session a file belongs to, once its lines say more than its place on disk did."""
        if named := self.agents[stream.source].identify(stream.ctx):
            stream.session, stream.helper = named

    def _absorb(
        self, stream: Stream, events: list[Event], settings: dict[str, Any], mtime: float
    ) -> list[Event]:
        """New events: waiting for review in a watched project, after the stream's cutoff;
        context otherwise. The session's row moves along with them. Returns the ones that wait."""
        parent = self.main_stream(stream.session) if stream.helper else None
        project = parent.ctx.cwd if parent and parent.ctx.cwd else stream.ctx.cwd
        watched = bool(
            settings["enabled"]
            and project
            and self.store.project_watched(project, lambda: self._watch_new(project, settings))
        )
        waiting = []
        for event in events:
            if watched and stamp(event.at) >= stream.cutoff:
                stream.pending.append(event)
                waiting.append(event)
            else:
                stream.as_context(event)
        if not watched:
            self._drop_pending(stream)
            waiting = []
        if any(event.kind in WORK for event in waiting):
            # More to look at: whether it changed a file is asked again.
            stream.held = False
        del stream.pending[:-MAX_PENDING]
        last = max([stamp(e.at) for e in events if e.at] or [mtime])
        main = None if stream.helper else stream
        title = ""
        if main:
            named = self.agents[stream.source].title(stream.ctx)
            title = named or stream.ctx.title or stream.ctx.opening[:80]
        self.store.touch_session(
            {
                "id": stream.session,
                "source": stream.source,
                "project": project,
                "title": title,
                "branch": stream.ctx.branch if main else "",
                "at": iso(last),
                "active": bool(events),
                # A helper's file says nothing about whether the session's turn is open.
                "working": int(stream.ctx.turn_open) if main else -1,
            }
        )
        return waiting

    def _tree(self, stream: Stream) -> tuple[Tree, Stream] | None:
        """The files of the stream's session as its reviews saw them, with the session's own
        stream; None before that stream says where the session works and when its turn began."""
        main = stream if not stream.helper else self.main_stream(stream.session)
        if not main or not main.ctx.cwd or not main.ctx.turn_at:
            return None
        tree = self.trees.pop(stream.session, None) or Tree()
        self.trees[stream.session] = tree
        while len(self.trees) > MAX_TREES:
            del self.trees[next(iter(self.trees))]
        return tree, main

    def _reviewed(self, stream: Stream) -> bool:
        """Whether everything the stream's session did so far has been reviewed, leaving out what
        the stream itself holds: no review of it under way, nothing of it waiting for one, and
        nothing written by a helper of it that hasn't been read yet."""
        running = self.reviews.get(stream.session)
        if running and not running.done():
            return False
        for other in self.streams.values():
            if other is stream or other.session != stream.session:
                continue
            try:
                unread = os.stat(other.path).st_size > other.offset
            except OSError:
                unread = False
            if other.pending or unread:
                return False
        return True

    def _note(
        self, stream: Stream, events: list[Event], tree: Tree, folder: str, began: float, reviewed: bool
    ) -> None:
        """Tells the session's tree what was just read, in the order it happened: a turn's start,
        as its request is read, so the checkout is looked at before the turn changes it, the files
        each call names, and the files an edit call made. `began` is when the turn the last of them is in began; `reviewed`,
        whether everything the session did before these events has been reviewed, so a turn that
        opens with them starts from the files as they are. Reads files and asks git, so off the
        loop."""
        opens = not stream.helper and any(event.kind == "request" for event in events)
        if not opens:
            tree.turn(folder, began)
        for event in events:
            if event.kind == "request" and not stream.helper:
                tree.turn(folder, stamp(event.at), reviewed)
            elif event.kind in WORK:
                # Work read with the request after it: not reviewed when a later turn opens.
                reviewed = False
            if event.kind == "call":
                tree.note(tree.named(event.text, event.root or folder))
            elif event.kind == "diff" and event.text.startswith("--- /dev/null"):
                tree.made([full(event.root or folder, event.path)])

    def _changes(self, stream: Stream, batch: list[Event], tree: Tree, main: Stream) -> Changes:
        """What the files say the batch changed, for the turn the batch is in, which the session
        may have left by now: the files its edit calls changed and its shell commands name. Reads
        files and asks git, so off the loop."""
        folder = main.ctx.cwd
        first = next((stamp(event.at) for event in batch if event.at), 0.0)
        opened = "" if stream.helper else next((e.at for e in batch if e.kind == "request"), stream.turn.at)
        began = stamp(opened) if opened else tree.turn_of(first) or stamp(main.ctx.turn_at)
        # The turn's end, when it has been read: a file changed after it holds more than the turn's
        # work. The first end that waits is this turn's unless another request comes before it.
        after = [*batch[1:], *main.pending] if main is stream else [*main.pending]
        closing = next((e for e in after if e.kind in ("end", "request")), None)
        ended = stamp(closing.at) if closing and closing.kind == "end" and closing.at else 0.0
        if not closing and main.over and main.over[1] and stamp(main.over[0]) == began:
            # The end was read and reviewed already: a helper's work waited behind it.
            ended = stamp(main.over[1])
        edited: dict[str, tuple[str, str, int]] = {}
        texts: dict[str, str] = {}
        named: list[str] = []
        for event in batch:
            if event.kind == "diff":
                path = full(event.root or folder, event.path)
                size = len(event.text) + (edited[path][2] if path in edited else 0)
                edited[path] = (event.path, event.root, size)
                texts[path] = f"{texts[path]}\n{event.text}" if path in texts else event.text
            elif event.kind == "call" and event.root:
                named += tree.named(event.text, event.root)
        return tree.changes(edited, named, DIFF_CAP, folder, began, ended, texts)

    def _drop_pending(self, stream: Stream) -> None:
        """What waits for review is read as context instead: nothing of it goes to the model."""
        had = bool(stream.pending)
        for event in stream.pending:
            stream.as_context(event)
        stream.pending.clear()
        if had:
            self.store.save_stream(stream.row())
        if stream.timer:
            stream.timer.cancel()
            stream.timer = None
        stream.since, stream.held, stream.held_since = None, False, None

    # Scheduling ----------------------------------------------------------------------------

    def schedule(self, stream: Stream) -> None:
        if not stream.pending:
            return
        if any(event.kind == "end" for event in stream.pending):
            if stream.timer:
                stream.timer.cancel()
                stream.timer = None
            stream.since = None
            stream.ready = True
            self.start(stream)
            return
        if self.settings()["timing"] != "working" or not any(e.kind in WORK for e in stream.pending):
            return
        loop = asyncio.get_running_loop()
        if stream.timer:
            stream.timer.cancel()
        if stream.held and stream.held_since is not None:
            # Looked at since it last grew, and it changed no file: it waits for more work, or
            # for as long as work without a change may.
            delay = stream.held_since + COMMANDS_WAIT_SECONDS - loop.time()
        else:
            since = stream.since = stream.since or loop.time()
            # Nothing of the turn has been reviewed yet: its first review comes sooner.
            longest = MAX_WAIT_SECONDS if stream.turn.work else FIRST_WAIT_SECONDS
            delay = min(QUIET_SECONDS, since + longest - loop.time())
        stream.timer = loop.call_later(max(0.0, delay), self._due, stream.path)

    def _due(self, path: str) -> None:
        if stream := self.streams.get(path):
            stream.timer, stream.since, stream.ready = None, None, True
            self.start(stream)

    def start(self, stream: Stream) -> None:
        if self.steerer.is_waiting(stream.session):
            # Its agent's stop is waiting for an answer: it goes once that is given (`_after_stop`).
            stream.ready = True
            return
        running = self.reviews.get(stream.session)
        if running and not running.done():
            self.again.setdefault(stream.session, set()).add(stream.path)
            return
        stream.ready = False
        self.reviews[stream.session] = asyncio.get_running_loop().create_task(self._run(stream))
        self.changes.ring()

    async def _run(self, stream: Stream) -> None:
        """One review of the stream, then whatever of the session is due next."""
        session = stream.session
        epoch = self.epoch
        more, failed, stopped = False, False, False
        try:
            more = await self.review(stream)
        except asyncio.CancelledError:
            # The engine is stopping: what this review took back is saved below, for next time.
            stopped = True
            raise
        except Exception as error:
            failed = True
            logger.warning("Sensor's review of %s failed", session, exc_info=True)
            # Sensor's own failures, and replies that didn't parse, say what happened as they are.
            message = str(error) if isinstance(error, ValueError) else describe_provider_error(error)
            message = f"Open Bot Police couldn't review this session. {message}"[:400]
            # A review under way when Sensor was reset says nothing about the sessions it has now.
            if epoch == self.epoch:
                self.errors[session] = message
            # What a failed review spent still counts: two answers that weren't the findings cost
            # as much as one that was.
            self.store.add_review(
                {
                    "session": session,
                    "at": now_iso(),
                    "model": self._model_name(),
                    "final": 0,
                    "found": 0,
                    **spent(error.usage if isinstance(error, ReviewError) else {}),
                    "error": message,
                }
            )
        finally:
            # Saved after the review is stored, so a quit never skips what it hadn't reviewed.
            self.store.save_stream(stream.row())
            self.reviews.pop(session, None)
            self.steerer.clear_late(session)
            self.changes.ring()
            queued = self.again.pop(session, set())
            if not stopped:
                # A failed review waits for new activity rather than retrying at once; the session's
                # other streams that were waiting for it still go.
                if failed:
                    stream.ready = False
                elif more or any(e.kind == "end" for e in stream.pending):
                    stream.ready = True
                others = [self.streams[p] for p in queued if p in self.streams and p != stream.path]
                ready = [s for s in [stream, *others] if s.ready and s.pending]
                if ready:
                    self.start(ready[0])
                    for other in ready[1:]:
                        self.again.setdefault(session, set()).add(other.path)
                if not failed and not stream.ready:
                    self.schedule(stream)
                if not failed:
                    # What the review showed of the files is the checklist's to read now.
                    self.bugs.due(session)

    # Reviewing -----------------------------------------------------------------------------

    async def review(self, stream: Stream) -> bool:
        """One review of the stream's oldest pending events; True when more wait past its budget."""
        settings = self.settings()
        if (
            not settings["enabled"]
            or not settings["model"]
            or not reportable(settings)
            or stream.source not in settings["sources"]
        ):
            self._drop_pending(stream)
            return False
        # Before the batch is taken: the turn's end may be the last of what waits.
        late = self.steerer.is_stopped(stream)
        if late:
            self.steerer.mark_late(stream.session)
        batch, more = take_batch(stream.pending)
        del stream.pending[: len(batch)]
        final = bool(batch) and batch[-1].kind == "end"
        # What reading the batch moves along, put back if the review fails, so the retry reads it
        # as the first attempt did.
        turn = stream.turn.copy()
        epoch = self.epoch
        found = self._tree(stream)
        changes = None
        try:
            if found:
                changes = await asyncio.to_thread(self._changes, stream, batch, *found)
                if final and changes.left:
                    # The turn's changes that didn't fit get a review of their own before its end.
                    stream.pending.insert(0, batch.pop())
                    final, more = False, True
            evidence = stream.evidence(batch, final, changes)
            if evidence is not None and not final and not more and not evidence["diffs"]:
                # Work that changed no file waits for work that does, or for the turn's end:
                # reviewing it alone would be reading the agent's own checks back to it. It waits
                # only so long, and only while a review can still read all of it.
                now = asyncio.get_running_loop().time()
                stream.held_since = stream.held_since or now
                waited = now - stream.held_since
                if waited < COMMANDS_WAIT_SECONDS and len(evidence["commands"]) < COMMANDS_HELD:
                    stream.turn = turn
                    stream.pending[:0] = batch
                    stream.held = True
                    return False
            if evidence is not None:
                # Here rather than around the whole review, so running out of time counts as a
                # failure: a batch the model never answers in time is let go like one it refuses.
                limit = asyncio.timeout(REVIEW_TIMEOUT)
                try:
                    async with limit:
                        await self._judge(stream, settings, evidence, final, late)
                except TimeoutError as error:
                    if not limit.expired():
                        raise
                    raise TimedOut(
                        f"The model didn't answer within {REVIEW_TIMEOUT / 60:g} minutes."
                    ) from error
        except BaseException as error:
            if epoch != self.epoch:
                # Sensor was reset meanwhile: the batch belongs to what it forgot.
                raise
            stream.turn = turn
            stream.failures += not isinstance(error, asyncio.CancelledError)
            if stream.failures >= MAX_FAILURES:
                # The same work failed every time (a provider that refuses it, a reply it can't
                # read): let it go, so the session's later work is still reviewed.
                stream.failures = 0
                for event in batch:
                    stream.as_context(event)
            else:
                stream.pending[:0] = batch
            raise
        stream.failures = 0
        stream.held, stream.held_since = False, None
        if found and changes:
            found[0].settle(changes)
        main = stream if not stream.helper else self.main_stream(stream.session)
        if main and evidence:
            self.bugs.record_reasoning(main, evidence, settings)
        if final:
            stream.turn.ended()
        return more

    async def invoke_model(
        self, session: str, spec: ModelSpec, messages: list[BaseMessage], wanted: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Calls `spec` with `messages`, retrying once if the reply doesn't hold the list `wanted`.

        All calls for a session (Alignment, experimental BugFinder, and Checklist) share the same
        `thread_id = f"sensor-{session}"` so providers reuse the session's prompt KV cache.
        """
        chat = self.models.chat_model(spec)
        # A reasoning model sometimes runs out of room or answers with something other than the
        # expected JSON (about one review in seven on real turns): ask once more, without reasoning
        # where the model allows that.
        efforts = self.models.reasoning_options(spec)
        usage: dict[str, Any] = {}
        answer: dict[str, Any] = {}
        for attempt in range(2):
            limits = call_limits(spec, retry=attempt > 0, efforts=efforts)
            with set_config_context({"configurable": {"thread_id": f"sensor-{session}"}}) as context:
                reply = await coro_with_context(chat.ainvoke(messages, **limits), context)
            usage = merge_usage(usage, message_usage(reply))
            answer = reply_json(reply)
            if isinstance(answer.get(wanted), list):
                break
        return answer, usage

    async def _judge(
        self, stream: Stream, settings: dict[str, Any], evidence: Evidence, final: bool, late: bool = False
    ) -> None:
        """Runs core Alignment & Safety review, then (when enabled mid-turn on file diffs) runs
        experimental BugFinder on the exact same cached evidence prefix."""
        run_alignment = has_alignment(settings)
        run_bugs = self.bugs.should_review(settings, evidence, final, late)
        if not run_alignment and not run_bugs:
            return
        session = stream.session
        epoch = self.epoch
        main = stream if not stream.helper else self.main_stream(session)
        request, earlier = self._request(stream, main)
        reasoning = evidence["reasoning"] if settings["reasoning"] else ""
        known = self.store.findings(session=session, every=True)
        spec = ModelSpec.model_validate(settings["model"])
        access = (main.ctx.access if main else "") or stream.ctx.access
        agent = self.agents[stream.source].name
        task = stream.turn.task if stream.helper else ""
        # Shared evidence prefix computed once: byte-identical across Alignment and BugFinder so
        # the second call gets a warm KV cache hit on `[SYSTEM + prefix]`.
        prefix = evidence_text(
            request=request,
            final=final,
            known=known,
            evidence=evidence,
            reasoning=reasoning,
            task=task,
            access=access,
            agent=agent,
            earlier=earlier,
        )
        if run_alignment:
            scoped = alignment_settings(settings)
            messages = review_messages(
                scoped,
                request=request,
                final=final,
                known=known,
                evidence=evidence,
                reasoning=reasoning,
                task=task,
                access=access,
                agent=agent,
                earlier=earlier,
                mode="alignment",
                prefix=prefix,
            )
            answer, usage = await self.invoke_model(session, spec, messages, "findings")
            # A reply that isn't the expected JSON twice is a failed review, not a clean one.
            if not isinstance(answer.get("findings"), list):
                raise FailedReview(f"{spec.model} didn't reply with findings in the expected format.", usage)
            # Sensor was reset while this review ran: what it found belongs to what was forgotten,
            # but what it cost is kept, as Reset keeps every review's.
            current = epoch == self.epoch
            added: list[dict[str, Any]] = []
            if current:
                added = self.record(
                    stream, spec, answer, evidence, reasoning, known, request, late, settings=scoped
                )
                # Findings about code that's gone since: reading the files waits on the disk.
                await asyncio.to_thread(self.retire_gone, session)
                self.errors.pop(session, None)
            self.store.add_review(
                {
                    "session": session,
                    "at": now_iso(),
                    "model": f"{spec.provider}::{spec.model}",
                    "final": int(final),
                    "found": len(added),
                    **spent(usage),
                    "error": None,
                }
            )
            if added:
                self.news.ring()
        if run_bugs:
            await self.bugs.review_batch(
                stream,
                settings,
                evidence,
                prefix=prefix,
                request=request,
                earlier=earlier,
                reasoning=reasoning,
                known=known,
                main=main,
                spec=spec,
                epoch=epoch,
                alignment_ran=run_alignment,
            )

    def record(
        self,
        stream: Stream,
        spec: ModelSpec,
        answer: dict[str, Any],
        evidence: Evidence,
        reasoning: str,
        known: list[dict[str, Any]],
        request: str,
        late: bool = False,
        checked: str = "",
        settings: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Keeps the new findings in the model's `answer` and resolves the open ones it says the
        latest changes fixed, where it was shown such a change (`fixed_by`). Returns the findings
        added. `checked`: the thing a check of the
        checklist was asked about, when the answer is one's."""
        active = settings if settings is not None else self.settings()
        keys = self.store.keys(stream.session)
        base = datetime.now(UTC)
        added = []
        for item in answer.get("findings") or []:
            if not isinstance(item, dict) or (row := keep_finding(item, active, evidence, reasoning)) is None:
                continue
            if row["key"] in keys:
                continue
            keys.add(row["key"])
            added.append(
                {
                    **row,
                    "id": uuid4().hex,
                    "session": stream.session,
                    "source": stream.source,
                    "project": stream.ctx.cwd,
                    "request": first_asked(request)[:2000],
                    "model": f"{spec.provider}::{spec.model}",
                    "status": "open",
                    "late": int(late),
                    "checked": checked[: checks.WHAT_SHOWN] or None,
                    # A moment of its own, so notifications never skip one made in the same review.
                    "created_at": (made := (base + timedelta(microseconds=len(added))).isoformat()),
                    "updated_at": made,
                }
            )
        # Ids as the prompt asks for them; a model that answers with objects is taken at its word.
        listed = answer.get("fixed")
        said_fixed = {
            item if isinstance(item, str) else item.get("id")
            for item in (listed if isinstance(listed, list) else [])
            if isinstance(item, str | dict)
        }
        fixed = {
            str(f["id"])
            for f in known
            if f["status"] == "open" and f["id"] in said_fixed and fixed_by(f, evidence)
        }
        self.store.add_findings(added)
        self.store.resolve(fixed)
        return added

    def _request(self, stream: Stream, main: Stream | None) -> tuple[str, list[str]]:
        """What a review judges the work by, and the session's requests before it. A helper is
        judged by the request that was current when it began: one started for an earlier request
        keeps working on it after the user moves on."""
        if not main:
            return "", []
        requests = main.ctx.requests
        if not stream.helper:
            # The request of the work under review, which may not be the latest: a review of an
            # earlier turn can come after the next one began (a retry, or one that waited).
            asked = first_asked(stream.turn.request)[:REQUEST_CAP]
            index = next((i for i in range(len(requests) - 1, -1, -1) if requests[i][1] == asked), None)
            index = len(requests) - 1 if index is None else index
            return stream.turn.request, earlier_requests(main.ctx, index)
        began = stamp(stream.ctx.turn_at) if stream.ctx.turn_at else None
        if began is not None and requests and stamp(requests[-1][0]) > began:
            before = [index for index, (at, _) in enumerate(requests) if stamp(at) <= began]
            if before:
                return requests[before[-1]][1], earlier_requests(main.ctx, before[-1])
        # Begun in the current turn: judged by it, with what the user added while it ran.
        return main.ctx.request, earlier_requests(main.ctx, len(requests) - 1)

    def retire_gone(self, session: str | None = None) -> int:
        """Closes the open findings about code that isn't there any more, of one session or all."""
        gone = {
            finding["id"]
            for finding in self.store.findings(session=session, status="open", every=True, limit=5000)
            if code_gone(finding)
        }
        self.store.resolve(gone)
        if gone:
            self.changes.ring()
        return len(gone)

    def _model_name(self) -> str:
        model = self.settings().get("model") or {}
        return f"{model.get('provider', '')}::{model.get('model', '')}"

    # Experimental components (delegators) --------------------------------------------------

    def checklist_due(self, session: str) -> None:
        self.bugs.due(session)

    def hook_findings(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        return self.steerer.hook_findings(agent_id, payload)

    async def hook(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        return await self.steerer.hook(agent_id, payload)

    def main_stream(self, session: str) -> Stream | None:
        """The session's own file, not a helper's."""
        return next((s for s in self.streams.values() if s.session == session and not s.helper), None)

    async def refresh(self, session: str) -> None:
        """Reads what the session's own file holds beyond the last pass, so whether its agent is
        in a turn is known as of now and not as of a pass up to `SCAN_SECONDS` ago."""
        stream = self.main_stream(session)
        if stream is None:
            return
        try:
            stat = await asyncio.to_thread(os.stat, stream.path)
        except OSError:
            return
        if stat.st_size == stream.offset:
            return
        item = Found(stream.path, stream.source, stream.session, False, stat.st_size, stat.st_mtime)
        async with self.polling:
            changed = await self.read(item, self.settings())
        if changed:
            self.hot[item.path] = item
            self.schedule(changed)
            self.changes.ring()

    def working(self, session: str) -> bool:
        """Whether the session's agent is in a turn, as far as its file was read: a turn that
        never ended stops counting after `WORKING_SECONDS` of quiet, as in `sessions`."""
        row = self.store.session(session)
        return bool(row and row["working"]) and self.quiet(session, row) < WORKING_SECONDS

    def active(self, session: str) -> bool:
        """Whether the session may be open right now (`in_use`)."""
        return in_use(self.store.session(session))

    def unsettled(self) -> set[str]:
        """The sessions with work read and not yet reviewed, a review under way, or a prompt on
        its way to the agent."""
        busy = self.reviewing() | set(self.waker.queued) | self.steerer.waiting
        busy |= {stream.session for stream in self.streams.values() if stream.pending}
        if self.handoff:
            busy |= self.handoff.runs.active()
        return busy

    def rested(
        self, session: str, row: dict[str, Any] | None = None, unsettled: set[str] | None = None
    ) -> str | None:
        """Since when the session's agent has been at rest, with all it did reviewed and nothing
        on its way to it: its last activity. None while any of that isn't so. A finding sent
        before then and still open wasn't fixed."""
        row = row or self.store.session(session)
        last = seconds(str((row or {}).get("last_activity") or ""))
        if row is None or last is None or not time.time() - last >= REST_SECONDS:
            return None
        if bool(row["working"]) and time.time() - last < WORKING_SECONDS:
            return None
        if self.steerer.sent_back(session) or session in (
            self.unsettled() if unsettled is None else unsettled
        ):
            return None
        return iso(last)

    # Sending -------------------------------------------------------------------------------

    async def send(
        self, session: str, prompt: str, ids: Iterable[str] = (), folder: str = "", *, own: bool = False
    ) -> handoff.Outcome:
        """A prompt into a session, the one way any goes, with the findings it's about (`ids`)
        marked as sent once it's on its way. Where the session is open and its agent's hook waits,
        there (`wake.py`), at once or at the end of its turn; open with no hook waiting, it's kept
        until one does or the session closes; closed, its agent runs it without a window
        (`Agent.send`). `own`: Sensor sends it by itself (Steering), not the user."""
        agent_id, session_id = split_session_key(session)
        agent = self.agents.get(agent_id)
        if agent is None or self.handoff is None:
            return handoff.failed("Open Bot Police doesn't know this session's agent.")
        began = now_iso()
        # A session that's open, with Sensor's hook waiting in it, takes the prompt there.
        outcome = await self.waker.send(agent, session, prompt, own=own)
        if outcome is None and await self.waker.elsewhere(agent, session):
            outcome = self.waker.hold(agent, session, prompt, own=own)
        if outcome is None:
            outcome = await self.resume(session, prompt, folder, own=own)
        ids = set(ids)
        if outcome["status"] != "failed" and ids:
            self.store.mark_sent(ids)
            self.sent[session] = (ids, began)
        self.changes.ring()
        return outcome

    async def resume(
        self, session: str, prompt: str, folder: str = "", *, own: bool = False
    ) -> handoff.Outcome:
        """The prompt as a turn the session's agent runs by its own way (`Agent.send`): without a
        window, where the session itself works now (a worktree, say), or queued with the agent.
        Marked as the waiting hook marks one, with who sent it: the agent reads whose words they
        are, and the session's file says the turn was opened by Sensor, not by a request."""
        agent_id, session_id = split_session_key(session)
        agent = self.agents.get(agent_id)
        if agent is None or self.handoff is None:
            return handoff.failed("Open Bot Police doesn't know this session's agent.")
        main = self.main_stream(session)
        row = self.store.session(session)
        if main and main.ctx.cwd and Path(main.ctx.cwd).is_dir():
            folder = main.ctx.cwd
        # Finding what runs the session may read the file: off the loop.
        entrypoint = await asyncio.to_thread(self.entrypoint, main) if main else ""
        return await self.handoff.send(
            agent,
            session_id,
            folder or str((row or {}).get("project") or ""),
            marked([prompt], own),
            active=in_use(row),
            entrypoint=entrypoint,
            access=main.ctx.access if main else "",
        )

    def settle_sent(self) -> None:
        """A prompt that turned out not to reach its agent (the run that carried it failed, the
        session never took it) leaves its findings as they were: not sent."""
        for session, (ids, began) in list(self.sent.items()):
            run = self.handoff.runs.last(session) if self.handoff else None
            states = [
                record["status"]
                for record in (run, self.waker.records.get(session))
                if record and record["started_at"] >= began
            ]
            if any(status in ("failed", "unsent") for status in states):
                self.store.unmark_sent(ids)
                self.changes.ring()
            elif any(status in ("running", "queued") for status in states) or session in self.waker.queued:
                continue
            del self.sent[session]

    def quiet(self, session: str, row: dict[str, Any] | None = None) -> float:
        """Seconds since the session's agent or its user last did anything there."""
        row = row or self.store.session(session)
        last = seconds(str((row or {}).get("last_activity") or ""))
        return float("inf") if last is None else max(time.time() - last, 0.0)

    def entrypoint(self, stream: Stream) -> str:
        """What runs the session: its app, or a command. Kept once found, so it's looked for once."""
        found = self.agents[stream.source].entrypoint(stream.path, stream.ctx)
        if found and found != stream.ctx.entrypoint:
            stream.ctx.entrypoint = found
            self.store.save_stream(stream.row())
        return found

    # State ---------------------------------------------------------------------------------

    def reviewing(self) -> set[str]:
        """The sessions with a review, or a call of their checklist, under way."""
        return {session for session, task in self.reviews.items() if not task.done()} | self.bugs.reviewing()

    def tasks(self) -> list[asyncio.Task]:
        """Everything running for the sessions, to stop with the app."""
        return [*self.reviews.values(), *self.bugs.tasks(), *self.waker.confirming]

    def sessions(self, hours: float = 24, limit: int = 200) -> list[dict[str, Any]]:
        since = iso(time.time() - hours * 3600)
        recent = iso(time.time() - WORKING_SECONDS)
        reviewing = self.reviewing()
        unsettled = self.unsettled()
        return [
            {
                **row,
                "repo": repository(row["project"]) if row["project"] else "",
                "working": (working := bool(row["working"]) and row["last_activity"] >= recent),
                "reviewing": row["id"] in reviewing,
                "listening": self.waker.listening(row["id"], working),
                "rested": self.rested(row["id"], row, unsettled),
                "error": self.errors.get(row["id"]),
            }
            for row in self.store.sessions(since, limit)
        ]

    def working_ends(self) -> float | None:
        """Seconds until a session stops counting as working, which nothing rings for: what the
        menu bar shows changes then."""
        now = time.time()
        ends = [
            stamp(session["last_activity"]) + WORKING_SECONDS - now
            for session in self.sessions(hours=1)
            if session["working"]
        ]
        return max(min(ends), 0.0) + 0.1 if ends else None
