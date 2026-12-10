"""Sensor's checklist: a second look for bugs, one case at a time.

A review reads a change once and says what is wrong with it. Asked instead what the change meets in
the project (the options, kinds of input, modes and callers it has to work with), and then to walk
concrete inputs through the changed code for each of those alone, the same model names about twice
as many of the bugs the change has in offline bug studies. So when the user
turns it on (with Bugs enabled), Sensor keeps a list for the turn under way (`list_messages`) and
checks the first things on it against everything the turn changed so far (`check_messages`), one
call each, side by side. A check's findings are kept like a review's (`findings.keep_finding`), so
each quotes the diff.

Both reuse the shared static system message (`review.SYSTEM`) and evidence prefix (`TASK_MARKER`),
so the provider's prompt cache is shared across the list call, all parallel check calls, and any
review sharing the same diff prefix.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from .review import SYSTEM, TASK_MARKER, bug_settings, split_cache_prefix, task_prompt

# The list names this many things at most, likeliest to go wrong first, and the first of them are
# checked: of the checks' findings that named a known bug, 22 of 25 came from the first six.
LISTED, CHECKED = 10, 6
# How much of a listed thing a check is asked about.
WHAT_SHOWN = 900
# One call's time limit. A check took 46 s at the median and 98 s at the ninth decile.
CALL_TIMEOUT = 180.0
# How much of the agent's reasoning in the turn the checklist keeps to show.
REASONING_KEPT = 12_000
# A change is listed and checked once its files were left alone this long, or kept changing this
# long: a check of a change half made walks its inputs through the wrong code.
SETTLED_SECONDS, UNSETTLED_SECONDS = 15.0, 60.0
# How often a session's worker looks at the turn's files again, and how long it goes on looking
# with nothing new: the turn's next review starts it again.
LOOK_SECONDS, IDLE_SECONDS = 5.0, 90.0
# Calls of every session's checklist at once.
AT_ONCE = 8

LIST = """Don't report findings this time. List what the changed code meets in this project: what the project already supports that can be in play together with the new or changed behaviour, so the change has to work with it. Look for:
- options, flags and settings that the changed functions read, or that change what reaches them;
- each kind of thing the changed functions can be given (every kind of class, node, statement, value or source the project supports, not only the kinds the agent's tests use);
- ways the code is run (a second run over its own output, a mode such as checking or completing, an older path kept for compatibility);
- the new behaviour twice in a row, one inside the other, and right before or after ordinary code that doesn't use it;
- callers of a changed function that pass what the change didn't think of.
Name each by what the code calls it, so it can be searched for. Leave out what the agent's commands already tried against the changed code. At most {items}, the likeliest to go wrong first.

Reply with JSON only: {{"meets": [{{"what": "<one line: the thing, and the case to check>", "names": ["<an identifier or option as the code writes it>"]}}]}}
When a thing comes in several kinds or forms in this project (every kind of class a function accepts, every place an option can be given, every shape a value can have), name them all in the item."""

CHECK = """Check only this, and report nothing else: {what}
Write concrete inputs in which it is in play together with the changed behaviour: one for each kind or form of the thing that the project supports, three at most, the kinds the agent's commands didn't try first. Walk each input through the code as the Diff leaves it, step by step, to what comes out. Then say what has to come out: what the request states, or, where the request doesn't speak of it, what the code did before the change. Report a finding only when the two differ, and name in its summary every kind or form that goes wrong, each with its input, so that the fix covers them all. When they are the same, or what you are shown isn't enough to tell, report no findings.

Reply with JSON only: {{"walk": "<each input and what the changed code does with it, in a few lines>", "findings": [...], "fixed": []}}, the findings in the JSON shape above."""


@dataclass
class Checklist:
    """One session's checklist, for the turn that began at `turn`. Kept in memory only: after a
    restart the turn's next review starts it again."""

    turn: str = ""
    # The latest list: what the change meets, likeliest to go wrong first.
    items: list[str] = field(default_factory=list)
    # The change the latest list was asked for, and the one the latest checks read (`digest`).
    listed: str = ""
    checked: str = ""
    # The end of what the turn's reviews read of the agent's reasoning.
    reasoning: str = ""
    # What runs: the session's worker, the call for a list, the checks side by side.
    worker: asyncio.Task | None = None
    listing: asyncio.Task | None = None
    checking: asyncio.Task | None = None
    # Something of the turn was reviewed while the worker ran: it goes on looking.
    again: bool = False
    # Since when the change has been new to the checks and not yet left alone.
    since: float | None = None
    # The agent came to a stop in the turn: from then on nothing of the checklist begins, also
    # once a finding sent the agent on, so the turn's later stops wait for nothing new.
    stopped: bool = False


def digest(diffs: dict[str, str]) -> str:
    """A change by what it is, so the same one isn't listed or checked twice."""
    text = "\n".join(f"{path}\n{diff}" for path, diff in sorted(diffs.items()))
    return hashlib.sha256(text.encode()).hexdigest()


def _evidence_prefix(review: list[BaseMessage]) -> str:
    text = str(review[-1].content)
    split = split_cache_prefix(text)
    return split[0] if split else text


def list_messages(review: list[BaseMessage]) -> list[BaseMessage]:
    """The call for a list: shares `review.SYSTEM` and the turn's whole-change evidence prefix,
    asking for the list at the end in place of findings."""
    prefix = _evidence_prefix(review)
    return [
        SystemMessage(content=SYSTEM),
        HumanMessage(content=f"{prefix}{TASK_MARKER}{LIST.format(items=LISTED)}"),
    ]


def listed(answer: dict[str, Any]) -> list[str]:
    """The things a reply lists, in its order."""
    meets = answer.get("meets")
    found = [
        item.get("what") for item in (meets if isinstance(meets, list) else []) if isinstance(item, dict)
    ]
    return [what.strip() for what in found if isinstance(what, str) and what.strip()][:LISTED]


def check_messages(review: list[BaseMessage], what: str) -> list[BaseMessage]:
    """The call that checks one listed thing: shares `review.SYSTEM` and the evidence prefix,
    followed by the bug rubric and the single check at the end."""
    prefix = _evidence_prefix(review)
    rubric = task_prompt(bug_settings({"categories": ["bug"], "extra": ""}))
    return [
        SystemMessage(content=SYSTEM),
        HumanMessage(
            content=f"{prefix}{TASK_MARKER}{rubric}\n\n## Check one thing\n{CHECK.format(what=what[:WHAT_SHOWN])}"
        ),
    ]
