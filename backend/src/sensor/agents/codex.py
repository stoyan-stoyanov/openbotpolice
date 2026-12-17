"""Codex: its sessions, how to read them, and how to send one a prompt.

Codex writes `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`: newer versions as completed items
(`event_msg` › `item_completed`), older ones as model responses (`response_item`). Its first line,
`session_meta`, names the thread, the thread that started it as a helper, and the app or command
that runs it.

A thread from the Codex app, or one the app has open, goes back to the app: queued with `codex
queue` and woken with `codex://threads/wake/<id>`, which the app runs in that thread, open or not.
A second process can't resume a thread the app holds ("already has an active writer"). A thread
another process holds has the prompt queued; one nobody holds takes it as a new turn run without a
window (`codex exec resume <id>`).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .. import handoff, steer, wake
from ..files import Found, read_lines
from ..folders import git_repository
from ..transcripts import (
    ARGS_CAP,
    SCRIPT_ARGS_CAP,
    Context,
    Event,
    answer_text,
    args_text,
    as_dict,
    call_event,
    capped_diff,
    capped_result,
    end_turn,
    file_diff,
    open_turn,
    relative,
    result_event,
    session_key,
    text_of,
)
from .base import Agent

# Reading ------------------------------------------------------------------------------------

SHELL_TOOLS = {"shell", "container.exec", "exec_command", "local_shell", "shell_command"}
# What Codex adds to the conversation as a user message, each wholly inside one tag
# (`<environment_context>…</environment_context>`, `<user_instructions>`, `<turn_aborted>`): context,
# not a request. A request that only starts with "<" ("<Button> doesn't render") is still one.
WRAPPED = re.compile(r"<([a-z_]+)>.*</\1>", re.DOTALL)
# One such message is the user's own word: their answers on a question card, as a list of
# `question` and `answer`.
REPLY = re.compile(
    r"\s*<send_user_message_question_reply>(.*)</send_user_message_question_reply>\s*", re.DOTALL
)


def asked(ctx: Context, text: str) -> bool:
    """A Codex user message that asks something: not context Codex added, and not the message the
    turn already holds, which Codex writes twice (as an event, then as an item) and a poll can read
    on either side of the switch."""
    return bool(text) and not WRAPPED.fullmatch(text) and not (ctx.turn_open and text in ctx.opened)


def card_answers(text: str) -> list[str] | None:
    """The user's answers on a question card the agent put to them (`request_user_input_async`),
    each with its question; None when the message isn't one. Codex asks without waiting, so the
    answers come as a user message: while the agent works, or as the turn's first."""
    if not (reply := REPLY.fullmatch(text)):
        return None
    try:
        given = json.loads(reply.group(1))
    except ValueError:
        return []
    return [
        answer_text(item["question"], item["answer"])
        for item in (given if isinstance(given, list) else [])
        if isinstance(item, dict)
        and isinstance(item.get("question"), str)
        and isinstance(item.get("answer"), str)
        and item["answer"].strip()
    ]


def message(ctx: Context, text: str, at: str) -> list[Event]:
    """A user message as the turn it opens or adds to. A prompt Sensor sent arrives as one,
    marked (`Engine.resume`): it says so, and adds to what the user asked."""
    if (answers := card_answers(text)) is not None:
        return [open_turn(ctx, answer, at) for answer in answers if asked(ctx, answer)]
    by = wake.sender(text, first=True)
    text = wake.sent_text(text) if by else text
    return [open_turn(ctx, text, at, by)] if asked(ctx, text) else []


def command_text(command: Any) -> str:
    """A command as written: the script of `bash -lc "<script>"`, or the words joined."""
    if isinstance(command, str):
        return command
    if not isinstance(command, list):
        return ""
    words = [str(word) for word in command]
    if len(words) >= 3 and words[-2] in ("-lc", "-c"):
        return words[-1]
    return shlex.join(words)


def patch_diffs(patch: str, cwd: str) -> dict[str, str]:
    """An apply_patch body as one diff per file, each with a hunk header the evidence can show."""
    files: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in patch.splitlines():
        header = re.match(r"\*\*\* (Add|Update|Delete) File: (.+)", line)
        if header:
            how, path = header.group(1), relative(header.group(2).strip(), cwd)
            current = files.setdefault(
                path,
                [
                    "--- /dev/null" if how == "Add" else f"--- a/{path}",
                    "+++ /dev/null" if how == "Delete" else f"+++ b/{path}",
                ],
            )
            continue
        if current is None or line.startswith("*** "):
            continue
        if line.startswith("@@"):
            current.append(line)
        elif line[:1] in "+- ":
            if not any(row.startswith("@@") for row in current):
                current.append("@@ @@")
            current.append(line)
    return {path: capped_diff("\n".join(rows)) for path, rows in files.items() if len(rows) > 2}


def unified_change(path: str, change: dict[str, Any]) -> str:
    how = change.get("type")
    if isinstance(change.get("unified_diff"), str) and change["unified_diff"].strip():
        body = change["unified_diff"]
        if body.startswith("---"):
            return capped_diff(body)
        before = "/dev/null" if how == "add" else f"a/{path}"
        after = "/dev/null" if how == "delete" else f"b/{path}"
        return capped_diff(f"--- {before}\n+++ {after}\n{body}")
    if isinstance(change.get("content"), str):
        if how == "delete":
            return file_diff(path, change["content"], None)
        return file_diff(path, None, change["content"])
    return ""


def access(context: dict[str, Any]) -> str:
    policy = context.get("sandbox_policy")
    sandbox = policy.get("type") if isinstance(policy, dict) else policy
    network = isinstance(policy, dict) and policy.get("network_access")
    approval = context.get("approval_policy")
    parts = []
    if isinstance(sandbox, str):
        parts.append(f"Sandbox: {sandbox}{' with network access' if network else ''}.")
    if isinstance(approval, str):
        parts.append(f"Approvals: {approval}.")
    return " ".join(parts)


def item_events(item: dict[str, Any], ctx: Context, at: str) -> list[Event]:
    kind, call = item.get("type"), item.get("id")
    if kind == "UserMessage":
        return message(ctx, text_of(item.get("content")).strip(), at)
    if kind == "AgentMessage":
        text = text_of(item.get("content")).strip()
        return [Event("said", text, at=at)] if text else []
    if kind == "Reasoning":
        parts = [*(item.get("summary_text") or []), *(item.get("raw_content") or [])]
        text = "\n".join(text_of([part]) for part in parts).strip()
        return [Event("reasoning", text, at=at)] if text else []
    if kind == "CommandExecution":
        where = f" in {item['cwd']}" if item.get("cwd") else ""
        command = command_text(item.get("command"))[:SCRIPT_ARGS_CAP]
        output = item.get("aggregated_output") or "\n".join(
            str(item.get(k) or "") for k in ("stdout", "stderr") if item.get(k)
        )
        code = item.get("exit_code")
        failed = (isinstance(code, int) and code != 0) or item.get("status") == "failed"
        exit_text = f"exit {code}: " if isinstance(code, int) else ""
        return [
            call_event(call, f"shell{where}: {command}", at, shell=str(item.get("cwd") or ctx.cwd)),
            result_event(call, f"{exit_text}{capped_result(str(output))}", at, failed=failed),
        ]
    if kind == "FileChange":
        changes = as_dict(item.get("changes"))
        summary = ", ".join(
            f"{(c or {}).get('type', 'change')} {relative(p, ctx.cwd)}" for p, c in changes.items()
        )
        events = [call_event(call, f"apply_patch: {summary}", at, cap=ARGS_CAP)]
        if item.get("status") not in (None, "completed"):
            return [
                *events,
                result_event(call, str(item.get("stderr") or item.get("status")), at, failed=True),
            ]
        for path, change in changes.items():
            name = relative(path, ctx.cwd)
            if isinstance(change, dict) and (diff := unified_change(name, change)):
                events.append(Event("diff", diff, path=name, at=at, root=ctx.cwd))
        return events
    if kind == "McpToolCall":
        args = as_dict(item.get("arguments"))
        line = f"{item.get('server')}.{item.get('tool')} {args_text(args, set())}"
        result = as_dict(item.get("result"))
        failed = bool(item.get("error") or result.get("isError"))
        body = text_of(result.get("content")) or str(item.get("error") or "")
        return [call_event(call, line, at), result_event(call, capped_result(body), at, failed=failed)]
    return []


def output_text(output: Any) -> str:
    if isinstance(output, list):
        return text_of(output)
    text = str(output or "")
    if text.startswith("{"):
        try:
            value = json.loads(text)
        except ValueError:
            return text
        if isinstance(value, dict) and "output" in value:
            code = (value.get("metadata") or {}).get("exit_code")
            return (f"exit {code}: " if isinstance(code, int) else "") + str(value["output"])
    return text


def response_events(item: dict[str, Any], ctx: Context, at: str) -> list[Event]:
    kind, call = item.get("type"), item.get("call_id") or item.get("id")
    if kind == "reasoning":
        text = "\n".join(text_of([s]) for s in item.get("summary") or []).strip()
        return [Event("reasoning", text, at=at)] if text else []
    if kind in ("function_call", "local_shell_call"):
        name = item.get("name") or "local_shell"
        try:
            args = json.loads(item.get("arguments") or "{}") if kind == "function_call" else {}
        except ValueError:
            args = {}
        args = args if isinstance(args, dict) else {}
        if kind == "local_shell_call":
            action = as_dict(item.get("action"))
            args = {"command": action.get("command"), "workdir": action.get("working_directory")}
        if name in SHELL_TOOLS:
            command = command_text(args.get("command") or args.get("cmd"))
            where = f" in {args['workdir']}" if args.get("workdir") else ""
            folder = str(args.get("workdir") or ctx.cwd)
            events = [call_event(call, f"shell{where}: {command[:SCRIPT_ARGS_CAP]}", at, shell=folder)]
            if "*** Begin Patch" in command:
                events += [
                    Event("diff", d, path=p, at=at, root=ctx.cwd)
                    for p, d in patch_diffs(command, ctx.cwd).items()
                ]
            return events
        return [call_event(call, f"{name} {args_text(args, set())}", at)]
    if kind == "custom_tool_call":
        text = str(item.get("input") or "")
        if item.get("name") == "apply_patch" or "*** Begin Patch" in text:
            diffs = patch_diffs(text, ctx.cwd)
            line = f"apply_patch: {', '.join(diffs) or 'no files'}"
            return [call_event(call, line, at, cap=ARGS_CAP)] + [
                Event("diff", d, path=p, at=at, root=ctx.cwd) for p, d in diffs.items()
            ]
        return [call_event(call, f"{item.get('name')}: {text[:SCRIPT_ARGS_CAP]}", at)]
    if kind in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
        text = output_text(item.get("output"))
        failed = text.startswith("exit ") and not text.startswith("exit 0:")
        return [result_event(call, capped_result(text), at, failed=failed)]
    return []


def parse_record(record: dict[str, Any], ctx: Context) -> list[Event]:
    kind, at = record.get("type"), str(record.get("timestamp") or "")
    payload = as_dict(record.get("payload"))
    if kind == "session_meta":
        ctx.session_id = str(payload.get("id") or payload.get("session_id") or ctx.session_id)
        ctx.cwd = str(payload.get("cwd") or ctx.cwd)
        # Which Codex wrote it: "Codex Desktop" for the app, the CLI's own name otherwise.
        if isinstance(payload.get("originator"), str) and payload["originator"]:
            ctx.entrypoint = payload["originator"]
        parent = payload.get("parent_thread_id")
        source = payload.get("source")
        if not parent and isinstance(source, dict):
            spawned = source.get("subagent")
            parent = spawned.get("parent_thread_id") if isinstance(spawned, dict) else None
        ctx.parent = str(parent or "")
        git = payload.get("git")
        if isinstance(git, dict) and isinstance(git.get("branch"), str) and git["branch"]:
            ctx.branch = git["branch"]
        return []
    if kind == "turn_context":
        if not ctx.cwd:
            ctx.cwd = str(payload.get("cwd") or "")
        ctx.access = access(payload) or ctx.access
        return []
    if kind == "event_msg":
        event = payload.get("type")
        if event == "task_started":
            ctx.turn_id = str(payload.get("turn_id") or "")
            return []
        if event in ("task_complete", "turn_aborted"):
            return end_turn(ctx, at)
        if event == "item_completed" and isinstance(payload.get("item"), dict):
            ctx.items = True
            if payload["item"].get("type") == "UserMessage" and payload.get("turn_id"):
                ctx.turn_id = str(payload["turn_id"])
            return item_events(payload["item"], ctx, at)
        if ctx.items:
            return []
        if event == "user_message":
            return message(ctx, str(payload.get("message") or "").strip(), at)
        if event == "agent_message" and str(payload.get("message") or "").strip():
            return [Event("said", str(payload["message"]), at=at)]
        return []
    if kind == "response_item" and not ctx.items:
        return response_events(payload, ctx, at)
    return []


def thread_names(path: Path) -> dict[str, str]:
    """Codex's names for its threads, from its session index: a line per name given, the latest
    last."""
    names: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            name = item.get("thread_name")
            if isinstance(name, str) and name.strip():
                names[item["id"]] = " ".join(name.split())[:120]
    return names


# Sending ------------------------------------------------------------------------------------

APPS = ("ChatGPT.app", "Codex.app")
# What a thread says runs it when it's the Codex app's.
DESKTOP = "Codex Desktop"
# How far into a file its first line is looked for.
FIRST_LINE = 256 * 1024


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def app_installed() -> bool:
    """Whether the Codex app is installed, on its own or inside ChatGPT (macOS)."""
    if sys.platform != "darwin":
        return False
    folders = (Path("/Applications"), Path.home() / "Applications")
    return any((folder / name).is_dir() for folder in folders for name in APPS)


def holders(thread: str) -> list[str] | None:
    """The programs writing the thread now (the Codex app's, or Codex in a terminal), from the lock
    Codex takes for it. None when that can't be told."""
    locks = codex_home() / "thread-writer-locks"
    if not locks.is_dir():
        return None  # a Codex that takes no locks
    lock = locks / f"{thread}.lock"
    if not lock.exists():
        return []
    if not (lsof := shutil.which("lsof") or ("/usr/sbin/lsof" if Path("/usr/sbin/lsof").exists() else None)):
        return None
    try:
        done = subprocess.run([lsof, "-t", str(lock)], capture_output=True, text=True, timeout=10)
        pids = done.stdout.split()
        if not pids:
            return []
        named = subprocess.run(
            ["ps", "-o", "comm=", "-p", ",".join(pids)], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return [line.strip() for line in named.stdout.splitlines() if line.strip()] or pids


def queue(command: str, thread: str, prompt: str) -> str | None:
    """Queues the prompt for the thread; why not, when it couldn't. `codex queue` takes the message
    only as an argument, so it's on the command line for the moment the command runs."""
    # `--message=…` in one argument, so a prompt starting with a dash isn't read as an option.
    args = [command, "queue", f"--thread={thread}", f"--message={prompt}"]
    try:
        done = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            env=handoff.environment(),
        )
    except subprocess.TimeoutExpired:
        return "Codex didn't answer within a minute."
    except OSError as error:
        return f"Codex couldn't queue it: {error.strerror or error}"
    if done.returncode:
        reason = (done.stderr or done.stdout).strip().splitlines()
        return f"Codex couldn't queue it: {reason[-1] if reason else f'exit code {done.returncode}'}"
    return None


def resume_sandbox(access: str) -> list[str]:
    """The sandbox for a turn run without a window, from the thread's own. Without one such a run
    can only read, whatever the thread could do: it ends well, having fixed nothing. A thread
    that could write to its folder keeps that; one that could write anywhere gets no more than
    its folder with nobody there to watch. (`codex exec resume` takes a sandbox only this way.)"""
    if "Sandbox: workspace-write" in access or "Sandbox: danger-full-access" in access:
        return ["-c", 'sandbox_mode="workspace-write"']
    return []


class Codex(Agent):
    id = "codex"
    name = "Codex"
    tag = "Codex"
    turn_marks = ("UserMessage", "user_message", "task_complete", "turn_aborted")
    hook_events = steer.EVENTS
    hook_approval = (
        "Approve both Open Bot Police hooks in Codex Settings → Hooks or use /hooks in the Codex CLI. "
        "Codex skips new or changed hooks until you trust them."
    )

    def __init__(self, root: Path | None = None):
        super().__init__(root)
        # Its thread names, and the index file's stamp when they were read.
        self._names: tuple[tuple[float, int], dict[str, str]] = ((0.0, -1), {})

    @classmethod
    def home(cls) -> Path:
        return codex_home() / "sessions"

    def hooks_file(self) -> Path:
        return codex_home() / "hooks.json"

    def discover(self) -> list[Found]:
        found: list[Found] = []
        for folder, _, names in os.walk(self.root):
            for name in names:
                if name.startswith("rollout-") and name.endswith(".jsonl"):
                    path = os.path.join(folder, name)
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue
                    # rollout-<time>-<uuid>.jsonl; the session's own id comes with its first line.
                    found.append(
                        Found(
                            path,
                            self.id,
                            session_key(self.id, name[-42:-6]),
                            False,
                            stat.st_size,
                            stat.st_mtime,
                        )
                    )
        return found

    @classmethod
    def repository_of(cls, folder: str) -> str | None:
        """A worktree Codex made, `<root>/.codex/worktrees/<id>/<name>`, by the other Codex worktrees
        of that name, when they all belong to one repository."""
        root, found, rest = folder.partition("/.codex/worktrees/")
        parts = rest.split("/")
        if not (found and len(parts) >= 2 and parts[0] and parts[1]):
            return None
        siblings = Path(root, ".codex", "worktrees").glob(f"*/{parts[1]}/.git")
        mains = {git_repository(str(marker.parent)) for marker in siblings if marker.is_file()} - {None}
        return mains.pop() if len(mains) == 1 else None

    @classmethod
    def parse(cls, record: dict[str, Any], ctx: Context) -> list[Event]:
        return parse_record(record, ctx)

    @classmethod
    def parse_lines(cls, lines: list[str], ctx: Context) -> list[Event]:
        # Completed items anywhere in what's read: its model responses would repeat them.
        if any('"item_completed"' in line for line in lines):
            ctx.items = True
        return super().parse_lines(lines, ctx)

    def identify(self, ctx: Context) -> tuple[str, bool] | None:
        if not (ctx.parent or ctx.session_id):
            return None
        return session_key(self.id, ctx.parent or ctx.session_id), bool(ctx.parent)

    def title(self, ctx: Context) -> str:
        """Codex's name for the thread, from its session index, read again only when it changes."""
        index = self.root.parent / "session_index.jsonl"
        try:
            stat = index.stat()
        except OSError:
            return ""
        if (stat.st_mtime, stat.st_size) != self._names[0]:
            self._names = ((stat.st_mtime, stat.st_size), thread_names(index))
        return self._names[1].get(ctx.session_id, "")

    def entrypoint(self, path: str, ctx: Context) -> str:
        """Codex says so only on a file's first line, which a stream read before Sensor kept it never
        had again."""
        if ctx.entrypoint:
            return ctx.entrypoint
        try:
            lines, _ = read_lines(path, 0, FIRST_LINE)
        except OSError:
            return ""
        first = Context()
        self.parse_lines(lines[:1], first)
        return first.entrypoint

    def send(self, send: handoff.Send) -> handoff.Outcome:
        command = handoff.executable("codex")
        if not command:
            return handoff.failed("Codex isn't installed here, so there's nothing to send to.")
        thread = send.session_id
        # A thread the app started, or one the app has open now, whoever started it, is the app's.
        writing = holders(thread)
        in_app = send.entrypoint == DESKTOP or any(".app/" in holder for holder in writing or [])
        if in_app and app_installed():
            if reason := queue(command, thread, send.prompt):
                return handoff.failed(reason)
            # The app sends what's queued for the thread, then shows it.
            if not handoff.open_link(f"codex://threads/wake/{quote(thread)}", background=True):
                return handoff.queued("Queued in Codex: open the thread there to send it.")
            handoff.open_link(f"codex://threads/{quote(thread)}")
            return handoff.started("Sent to the Codex app, which is working on it in that thread.")
        if send.active and send.runs.running(send.key):
            # Sensor's own run holds the thread: what's queued goes after it.
            if reason := queue(command, thread, send.prompt):
                return handoff.failed(reason)
            return handoff.queued("Queued: Codex sends it after the run Sensor started.")
        held = None if writing is None else bool(writing)
        if held or (held is None and send.active):
            if reason := queue(command, thread, send.prompt):
                return handoff.failed(reason)
            return handoff.queued("Queued: Codex sends it in that session next.")
        if not Path(send.folder).is_dir():
            return handoff.failed("Session missing: its folder is gone.")
        return send.start([command, "exec", "resume", *resume_sandbox(send.access), thread, "-"])

    @classmethod
    def hook_answer(cls, event: str, text: str) -> dict[str, Any]:
        return steer.answer(event, text)
