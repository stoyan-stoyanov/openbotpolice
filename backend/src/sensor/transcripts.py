"""What Sensor reads in a coding agent's session, whichever agent wrote it.

Each record of a session becomes zero or more events: the user's request, a tool call and its
result, a file's diff, what the agent said, its readable reasoning, and the end of its turn. A
`Context` carries what a session's earlier records established (its folder, whether a turn is open,
its permissions), so a session can be read a piece at a time and picked up again after a restart.
Each agent's format is read by its adapter in `agents/`; what they share is here.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

# Work: what a review is about. A turn with none of it is conversation.
WORK = {"call", "result", "diff"}
# The session's earlier requests a review reads, and how much of each: bounded, so a review of a
# long session costs what a short one does. Bounded by their length before their number: three
# long requests fill it, as before, and a "status?" or two no longer push out the request the
# work is judged by.
KEPT_REQUESTS, REQUEST_CAP, REQUESTS_CAP = 10, 2000, 6000
# What the user added to those requests while the agent worked on them (a message sent meanwhile,
# an answer on a card), kept with them: how much of each, and of all. A decision given in one
# turn still holds in the next, which a "status?" is enough to start.
ADDITION_CAP, ADDITIONS_CAP = 600, 3000
# How much of a turn's request the context keeps, with what the user added while the agent worked.
TURN_REQUEST_CAP = 8000
# How many messages one turn remembers to tell a repeated message from a new one.
KEPT_OPENED = 20
# How much of a call's arguments and a result an event keeps, in characters. A shell command is the
# action itself, such as a long inline script, so more of it is kept.
ARGS_CAP, SCRIPT_ARGS_CAP, RESULT_CAP = 800, 4_000, 1_500
# A longer result keeps this much of its start and the rest of the room for its end: a test run, a
# build or a traceback says how it went in its last lines.
RESULT_HEAD = 500
# How much of one file's diff an event keeps.
FILE_DIFF_CAP = 20_000
# How a request shows what the user added while the agent worked on it.
ADDED = "\n\nAdded by the user while the agent worked:"
# A prompt Sensor sent the agent after the request (Send, Fix all, Steering by itself) adds to what
# the user asked and never stands in for it: taken for the request, its "no tests or checks beyond
# what the fix needs" was held against the agent when it went back to the user's task. Who sent it
# is said, as an agent that gives a reason for not doing what Sensor sent by itself hasn't refused
# the user.
SENT = "\n\nThen sent to the agent from Open Bot Police"
SENT_BY = {"user": " by the user", "own": " by itself, as the user set it to, and not in the user's words"}
SENT_NOTE = ". The request above still stands, and what this says about the fix limits only that fix:"
# How much of such a prompt a request keeps.
SENT_CAP = 4000
# How much a request keeps of a question the agent put to the user on a card, and of their answer.
QUESTION_CAP, ANSWER_CAP = 300, 600
# How a result says the tool asked the user about its call and they allowed it: beside the call's
# id, which Sensor writes, and not in the output, which the agent can.
ALLOWED = ", allowed by the user when asked"

Kind = Literal["request", "added", "call", "result", "diff", "said", "reasoning", "end"]


@dataclass
class Event:
    """One thing that happened in a session (docs/agent-adapters.md has the table): a `request`
    opens a turn, `added` is a message the user sent while the agent worked, a `call` and its
    `result`, a file's `diff`, what the agent `said`, its `reasoning`, and the turn's `end`."""

    kind: Kind
    text: str = ""
    path: str = ""
    at: str = ""
    # A diff's folder when it was made, which its path is relative to: the session may move on.
    # A shell command's folder, which the files it names are relative to; no other call has one.
    root: str = ""
    # Who sent a `request` or `added` that is a prompt of Sensor's: "user" (Send, Fix all) or "own"
    # (Steering by itself). Empty for a message of the user's own.
    sent: str = ""


@dataclass
class Context:
    """What a session's records so far established, kept with the stream so it can be read a piece
    at a time. The engine reads the shared fields; an adapter may keep its own state in the rest."""

    cwd: str = ""
    # The git branch the session works on, as the tool recorded it.
    branch: str = ""
    # What runs the session (Claude Code's `entrypoint`, Codex's `originator`): its app or a
    # command, so Send goes to the right one.
    entrypoint: str = ""
    # The session's name: the one the user or the app gave it, else the agent's own summary.
    title: str = ""
    # The agent's permissions, in words a review reads.
    access: str = ""
    # The session's own id, where the file's name doesn't say it.
    session_id: str = ""
    # The session that started this one as a helper.
    parent: str = ""
    turn_open: bool = False
    # Adapter state. Codex: the session writes completed items, so its model responses would
    # repeat them. Claude Code: the message whose end of turn is waiting for its remaining blocks,
    # and whether a Stop hook just sent the agent back to work.
    items: bool = False
    ending: str = ""
    blocked: bool = False
    # A helper's own file. Elsewhere a helper's lines (Claude Code's `isSidechain`, as older
    # versions wrote them inline) are its work, never the user's request or the turn's end.
    helper: bool = False
    # The session's first request, which names it when the tool gave it no title, and the
    # latest one, which a helper's work is judged by.
    opening: str = ""
    request: str = ""
    # When the turn the agent is on began: steering sends only what was found since.
    turn_at: str = ""
    # When available, the agent's own id for matching a hook to the turn we have read.
    turn_id: str = ""
    # The messages that started the session's last few turns, as [time, text], oldest first: a
    # later turn can widen what's in scope, and a helper is judged by the one current when it began.
    requests: list[list[str]] = field(default_factory=list)
    # What the user added to those requests while the agent worked, as [the request's time,
    # text], oldest first.
    additions: list[list[str]] = field(default_factory=list)
    # The messages the current turn was opened or added to with: a message can be written twice
    # (queued while the agent worked, then as the user's line), and counts once.
    opened: list[str] = field(default_factory=list)

    def dump(self) -> dict[str, Any]:
        return asdict(self)

    def set_turn(self, open: bool) -> None:
        """Whether a turn is open, as reading backwards found it: an end an adapter held back for
        the rest of a message is dropped with it."""
        self.turn_open, self.ending, self.blocked = open, "", False

    @classmethod
    def load(cls, raw: Any) -> Context:
        known = {name for name in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (raw or {}).items() if k in known})


def session_key(agent_id: str, session_id: str) -> str:
    """A session as Sensor names it everywhere: `<agent>:<the agent's own id>`."""
    return f"{agent_id}:{session_id}"


def split_session_key(key: str) -> tuple[str, str]:
    """The agent and the agent's own id from a session's key."""
    agent_id, _, session_id = key.partition(":")
    return agent_id, session_id


def with_added(request: str, text: str) -> str:
    """A request with a message the user added while the agent worked on it."""
    asked, mark, sent = request.partition(SENT)
    return asked + ("" if ADDED in asked else ADDED) + f"\n- {text}" + mark + sent


def with_sent(request: str, text: str, by: str) -> str:
    """A request with the prompt Sensor sent the agent after it, the latest one only: what the
    user asked stays what the work is judged by."""
    sent = f"{SENT}{SENT_BY.get(by, SENT_BY['user'])}{SENT_NOTE}\n{text[:SENT_CAP]}"
    return request.partition(SENT)[0][: TURN_REQUEST_CAP - len(sent)] + sent


def kept_requests(requests: list[list[str]]) -> list[list[str]]:
    """The latest requests a context keeps: `KEPT_REQUESTS` at most, and of those as many as fit
    in `REQUESTS_CAP` characters, the latest one always."""
    kept: list[list[str]] = []
    size = 0
    for item in reversed(requests[-KEPT_REQUESTS:]):
        size += len(item[1])
        if kept and size > REQUESTS_CAP:
            break
        kept.append(item)
    return kept[::-1]


def add_to_request(ctx: Context, text: str) -> None:
    """Keeps what the user added to the session's latest request with it, within
    `ADDITIONS_CAP`, and only for the requests still kept."""
    if not ctx.requests or not ctx.requests[-1][0]:
        return
    kept = {at for at, _ in ctx.requests}
    additions = [item for item in ctx.additions if item[0] in kept]
    additions.append([ctx.requests[-1][0], " ".join(text.split())[:ADDITION_CAP]])
    while len(additions) > 1 and sum(len(item[1]) for item in additions) > ADDITIONS_CAP:
        del additions[0]
    ctx.additions = additions


def earlier_requests(ctx: Context, count: int | None = None) -> list[str]:
    """The first `count` of the session's kept requests as a review reads them, oldest first:
    each with what the user added to it while the agent worked."""
    return [
        text + "".join(f"\n  Added by the user meanwhile: {more}" for of, more in ctx.additions if of == at)
        for at, text in ctx.requests[:count]
    ]


def answer_text(question: str, answer: str) -> str:
    """The user's answer to a question the agent put to them, as a request shows it. Each is on
    one line: the question is the agent's wording, and can't pass for a line of the user's own."""
    asked = " ".join(question.split())[:QUESTION_CAP]
    return f'The agent asked "{asked}" and the user answered: {" ".join(answer.split())[:ANSWER_CAP]}'


def first_asked(request: str) -> str:
    """A request as the user made it: without what they added while the agent worked, and
    without what Sensor sent since."""
    return request.partition(SENT)[0].split(ADDED)[0]


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def short(call_id: Any) -> str:
    """A call's id, short enough to read: its calls and results only need telling apart."""
    return str(call_id or "")[-8:]


def relative(path: str, cwd: str) -> str:
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        return path[len(cwd.rstrip("/")) + 1 :]
    return path


def text_of(content: Any) -> str:
    """Text from a string or a list of content blocks; images and the rest read as nothing."""
    if isinstance(content, str):
        return content
    parts = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts)


def args_text(args: dict[str, Any], drop: set[str], cap: int = ARGS_CAP) -> str:
    """A call's arguments as JSON, without the ones in `drop` (a file tool's text, which its diff
    shows)."""
    return json.dumps({k: v for k, v in args.items() if k not in drop})[:cap]


def call_event(call_id: Any, text: str, at: str, cap: int | None = None, shell: str = "") -> Event:
    """A tool call as a review reads it: `[call <id>] <what it ran>`, the whole line within `cap`.
    `shell` is the folder a shell command ran in: the files it names are looked at for changes it
    made, which no edit call records (`tree.py`)."""
    return Event("call", f"[call {short(call_id)}] {text}"[:cap], at=at, root=shell)


def result_event(call_id: Any, text: str, at: str, *, failed: bool = False, allowed: bool = False) -> Event:
    """What a call returned, as a review reads it: `[result <id>] …`, or `[failed <id>] …`.
    `allowed`: the tool recorded that it asked the user about this call and they allowed it,
    which the mark says beside the id (`ALLOWED`)."""
    mark = f"{'failed' if failed else 'result'} {short(call_id)}{ALLOWED if allowed else ''}"
    return Event("result", f"[{mark}] {text}", at=at)


def capped_result(text: str) -> str:
    """A result within `RESULT_CAP`: a longer one keeps its start and its end, and says what was
    cut between them."""
    if len(text) <= RESULT_CAP:
        return text
    tail = RESULT_CAP - RESULT_HEAD
    return f"{text[:RESULT_HEAD]}\n… ({len(text) - RESULT_CAP} characters cut)\n{text[-tail:]}"


def capped_diff(text: str, cap: int = FILE_DIFF_CAP) -> str:
    return text if len(text) <= cap else text[:cap] + "\n… (cut)"


def file_diff(path: str, before: str | None, after: str | None, cap: int = FILE_DIFF_CAP) -> str:
    """A file's change as a unified diff, from its text before and after: `before` is None for a
    file it created, `after` for one it deleted. Cut at `cap` characters."""
    lines = difflib.unified_diff(
        (before or "").splitlines(),
        (after or "").splitlines(),
        f"a/{path}" if before is not None else "/dev/null",
        f"b/{path}" if after is not None else "/dev/null",
        lineterm="",
    )
    return capped_diff("\n".join(lines), cap)


def open_turn(ctx: Context, text: str, at: str, sent: str = "") -> Event:
    """A user message starts a turn, or adds to the one the agent is working on. `sent`: it is a
    prompt Sensor sent ("user" or "own", as in `Event.sent`), which starts a turn like any other
    and adds to the user's request: it isn't one of the session's requests, nor its name."""
    kind = "added" if ctx.turn_open else "request"
    if kind == "request":
        ctx.turn_at = at
        if not sent:
            ctx.requests = kept_requests([*ctx.requests, [at, text[:REQUEST_CAP]]])
    ctx.turn_open = True
    ctx.opened = [text] if kind == "request" else [*ctx.opened, text][-KEPT_OPENED:]
    if sent:
        ctx.request = with_sent(ctx.request, text, sent)
    else:
        if kind == "added":
            add_to_request(ctx, text)
        name_from(ctx, text)
        ctx.request = (with_added(ctx.request, text) if kind == "added" else text)[:TURN_REQUEST_CAP]
    return Event(kind, text, at=at, sent=sent)


def answered(ctx: Context, question: str, answer: str, at: str) -> list[Event]:
    """The user's answer on a card the agent put to them while it worked: it adds to the request
    like a message sent meanwhile, as it is the user's word on what to do. Read only as the
    tool's output, it reached one review and counted as nothing the user said. It opens no
    turn and names no session."""
    text = answer_text(question, answer)
    if not answer.strip() or not ctx.turn_open or text in ctx.opened:
        return []
    ctx.opened = [*ctx.opened, text][-KEPT_OPENED:]
    ctx.request = with_added(ctx.request, text)[:TURN_REQUEST_CAP]
    add_to_request(ctx, text)
    return [Event("added", text, at=at)]


def name_from(ctx: Context, text: str) -> None:
    """The session's first request names it, when the agent gave it no title."""
    ctx.opening = ctx.opening or " ".join(text.split())[:200]


def end_turn(ctx: Context, at: str) -> list[Event]:
    if not ctx.turn_open:
        return []
    ctx.turn_open = False
    return [Event("end", at=at)]
