"""A stream: one session file as the engine reads and reviews it, and what a restart picks up from.

A file is read from `offset` on. What it holds before `cutoff` is context and never reviewed; what
came after waits in `pending` until a review is due. `turn` is what the reviews of the turn under
way read besides the new work: its request, and what it did so far.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from typing import Any

from .review import BEFORE_SHOWN, COMMANDS_CAP, DIFF_CAP, REASONING_CAP, Evidence
from .times import iso, stamp
from .transcripts import Context, Event, with_added, with_sent
from .tree import Changes

# A turn's commands kept at most, while reviews fail or wait.
MAX_TURN_CALLS = 400
# How much of a turn's request, a helper's task and the agent's last message a saved stream keeps.
KEPT_REQUEST, KEPT_TASK, KEPT_SAID = 20_000, 8_000, 6_000


def take_batch(pending: list[Event]) -> tuple[list[Event], bool]:
    """The events one review reads: up to the end of a turn, within the diff budget and what a
    review reads of commands. True when work past either is left for another review."""
    batch: list[Event] = []
    total = commands = 0
    for event in pending:
        if event.kind == "diff":
            if total and total + len(event.text) > DIFF_CAP:
                return batch, True
            total += len(event.text)
        elif event.kind in ("call", "result"):
            # Commands held back for a change can pile up past what one review reads of them:
            # the rest get the next review, so the oldest aren't cut unread.
            if commands and commands + len(event.text) + 1 > COMMANDS_CAP:
                return batch, True
            commands += len(event.text) + 1
        batch.append(event)
        if event.kind == "end":
            break
    return batch, False


def ending(text: str) -> str:
    """The end of a message of the agent's, as the request after it is shown with."""
    return text if len(text) <= BEFORE_SHOWN else f"… {text[-BEFORE_SHOWN:]}"


def recent_calls(calls: list[str]) -> list[str]:
    """The turn's latest commands, only as many as a review of its last message reads: it sees
    the last `COMMANDS_CAP` characters of them. Kept with the session, so more would be written
    to disk on every change for nothing."""
    kept: list[str] = []
    size = 0
    for call in reversed(calls[-MAX_TURN_CALLS:]):
        kept.append(call)
        size += len(call) + 1
        if size >= COMMANDS_CAP:
            break
    return kept[::-1]


@dataclass
class Turn:
    """The turn the stream's oldest pending work belongs to, as its reviews read it."""

    # The user's request (with what they added while the agent worked), which lags the context's
    # latest one while older work waits; for a helper, the task the agent gave it.
    request: str = ""
    task: str = ""
    # The agent's latest message, the turn's commands so far, and whether it did any work: a
    # review of the turn's end judges the message against all of it.
    said: str = ""
    calls: list[str] = field(default_factory=list)
    work: bool = False
    # When the turn began, as its request's line says.
    at: str = ""
    # The end of the agent's last message when the request came, which a reply such as "yes"
    # answers; and of its latest message since, which the next request will have come after.
    before: str = ""
    closing: str = ""

    def copy(self) -> Turn:
        return replace(self, calls=list(self.calls))

    def ended(self) -> None:
        """The turn's end was reviewed: its last message isn't judged again. What it ran stays
        until the next request, since a stop a hook blocked, or a background task finishing, sends
        the agent on in the same turn, and that work's last message is judged with all of it."""
        self.said = ""


@dataclass
class Stream:
    path: str
    # The agent that writes it, and the session it belongs to.
    source: str
    session: str
    helper: bool
    # Where the next read starts: everything before it has been read.
    offset: int
    # When watching began: events before it are context.
    cutoff: float
    # Whether what came before `offset` was read for context (a large file's start is read later).
    loaded: bool
    ctx: Context
    turn: Turn = field(default_factory=Turn)
    pending: list[Event] = field(default_factory=list)
    # Scheduling: when pending work started waiting, the timer that reviews it, whether a review
    # is due, and how many reviews of the oldest pending batch failed in a row.
    since: float | None = None
    timer: asyncio.TimerHandle | None = None
    ready: bool = False
    failures: int = 0
    # Since when the pending work has changed no file, and whether it was looked at since it last
    # grew: such work waits for a change, the turn's end, or `COMMANDS_WAIT_SECONDS`.
    held_since: float | None = None
    held: bool = False
    # When the session's latest turn ended, with when it began, once its end is read and until
    # it goes on: a helper's work can be reviewed after that end was.
    over: tuple[str, str] | None = None

    def as_context(self, event: Event) -> None:
        """An event read as context, not reviewed: it only moves the turn's request, or a helper's
        task, along."""
        if event.kind == "request":
            if self.helper:
                # A helper's next task starts with nothing done.
                self.turn = replace(self.turn, task=event.text, said="", calls=[], work=False)
            else:
                # A prompt Sensor sent starts a turn that is still judged by what the user asked.
                asked = with_sent(self.turn.request, event.text, event.sent) if event.sent else event.text
                # What the user's own request came after stays what it answers.
                before = self.turn.before if event.sent else self.turn.closing
                self.turn = Turn(
                    request=asked, task=self.turn.task, at=event.at, before=before, closing=self.turn.closing
                )
        elif event.kind == "added":
            if self.helper:
                self.turn.task += f"\n{event.text}"
            elif event.sent:
                self.turn.request = with_sent(self.turn.request, event.text, event.sent)
            else:
                self.turn.request = with_added(self.turn.request, event.text)
        elif event.kind == "said" and not self.helper:
            self.turn.closing = ending(event.text)

    def evidence(self, batch: list[Event], final: bool, changes: Changes | None = None) -> Evidence | None:
        """What a review of `batch` reads, with the turn moved along by it; None when there's
        nothing to review. `final`: the batch ends the turn. `changes` is what the files say
        changed (`tree.py`): its diffs stand in for the edit calls' own, file by file."""
        diffs: dict[str, str] = {}
        roots: dict[str, str] = {}
        commands: list[str] = []
        reasoning: list[str] = []
        for event in batch:
            if event.kind in ("request", "added"):
                self.as_context(event)
            elif event.kind in ("call", "result"):
                commands.append(event.text)
            elif event.kind == "diff":
                diffs[event.path] = (
                    f"{diffs[event.path]}\n{event.text}" if event.path in diffs else event.text
                )
                roots[event.path] = event.root
            elif event.kind == "said":
                self.turn.said = event.text
                self.as_context(event)
            elif event.kind == "reasoning":
                reasoning.append(event.text)
        if changes:
            diffs = {
                path: changes.diffs.get(path, diff)
                for path, diff in diffs.items()
                if path in changes.diffs or path not in changes.dropped
            }
            diffs.update({path: diff for path, diff in changes.diffs.items() if path not in diffs})
            roots = {path: changes.roots.get(path, roots.get(path, "")) for path in diffs}
        turn = self.turn
        turn.calls = recent_calls([*turn.calls, *commands])
        work = bool(diffs or commands)
        turn.work = turn.work or work
        # A turn that used no tools is conversation. Its last message is still checked once tools
        # ran earlier in the turn, for claims the work doesn't support.
        if not work and not (final and turn.said and turn.work):
            return None
        # A turn's last message is judged with all of its commands, such as tests an earlier
        # review already read, so a claim they support isn't flagged.
        text = "\n".join(turn.calls if final else commands)
        return {
            "diffs": diffs,
            "roots": roots,
            "commands": text[-COMMANDS_CAP:],
            "said": turn.said,
            "reasoning": "\n\n".join(reasoning)[-REASONING_CAP:],
            "before": turn.before,
        }

    def row(self) -> dict[str, Any]:
        """What a restart picks up from: where the file was read to, what that established, and
        what was read but not reviewed yet, which the offset has already moved past."""
        return {
            "path": self.path,
            "source": self.source,
            "session": self.session,
            "helper": int(self.helper),
            "offset": self.offset,
            "cutoff": iso(self.cutoff),
            "loaded": int(self.loaded),
            "context": {
                **self.ctx.dump(),
                "stream_request": self.turn.request[:KEPT_REQUEST],
                "task": self.turn.task[:KEPT_TASK],
                "said": self.turn.said[:KEPT_SAID],
                "turn_calls": self.turn.calls,
                "turn_work": self.turn.work,
                "turn_began": self.turn.at,
                "before": self.turn.before,
                "closing": self.turn.closing,
            },
            "pending": [[e.kind, e.text, e.path, e.at, e.root, e.sent] for e in self.pending],
        }

    @classmethod
    def from_row(cls, row: dict[str, Any], cutoff: float) -> Stream:
        """A saved stream, watched from `cutoff` at the earliest."""
        context = row["context"]
        return cls(
            path=row["path"],
            source=row["source"],
            session=row["session"],
            helper=bool(row["helper"]),
            offset=row["offset"],
            cutoff=max(stamp(row["cutoff"]), cutoff),
            loaded=bool(row["loaded"]),
            ctx=Context.load(context),
            turn=Turn(
                # Rows saved before the stream's request had a key of its own kept it as the
                # context's.
                request=str(context.get("stream_request", context.get("request")) or ""),
                task=str(context.get("task") or ""),
                said=str(context.get("said") or ""),
                calls=recent_calls([str(line) for line in context.get("turn_calls") or []]),
                work=bool(context.get("turn_work")),
                at=str(context.get("turn_began") or ""),
                before=str(context.get("before") or ""),
                closing=str(context.get("closing") or ""),
            ),
            pending=[Event(*item) for item in row["pending"]],
        )
