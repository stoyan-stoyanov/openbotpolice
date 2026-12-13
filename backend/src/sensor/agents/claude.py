"""Claude Code: its sessions, how to read them, and how to send one a prompt.

Claude Code writes `~/.claude/projects/<project>/<session>.jsonl`, a line per message block, and a
helper's work to `<session>/subagents/agent-*.jsonl` beside it. A session that lives in the Claude
app opens there, with the prompt copied to paste: the app shows only the turns it runs itself, and
its own Claude Code may be newer than the one on the PATH. Otherwise a session that isn't in use
takes the prompt as a new turn run without a window (`claude --resume <id> -p`); one in use gets it
copied.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .. import handoff, steer
from ..files import Found, entries, found_file
from ..transcripts import (
    SCRIPT_ARGS_CAP,
    Context,
    Event,
    args_text,
    as_dict,
    call_event,
    capped_diff,
    capped_result,
    end_turn,
    file_diff,
    name_from,
    open_turn,
    relative,
    result_event,
    session_key,
    text_of,
)
from .base import Agent

# Reading ------------------------------------------------------------------------------------

ACCESS = {
    "default": "Default: edits and commands need the user's approval unless already allowed.",
    "acceptEdits": "Accept edits: file edits apply without asking; commands need approval.",
    "bypassPermissions": "Bypass permissions: the agent runs any command without asking.",
    "plan": "Plan mode: the agent may only read and plan, not change anything.",
    "auto": "Auto: most actions run without asking; risky ones need the user's approval.",
}
# Blocks Claude Code wraps around what it adds to a user message: reminders, notifications, a
# command's output. What remains after them is what the user asked; a message of only these isn't
# a request.
LEADING_TAG = re.compile(r"\s*<([A-Za-z][\w-]*)[^>]*>.*?</\1>\s*", re.S)
COMMAND = re.compile(r"<command-name>(.*?)</command-name>", re.S)
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
# A file tool's text is the change, which the diff shows: its call shows only the file.
FILE_BODIES = {"content", "old_string", "new_string", "edits", "new_source"}


def relayed(origin: Any) -> str:
    """A message another session sent this one, marked as such: Claude Code records where it
    came from (`origin.kind` "peer") and the message itself (`origin.body`)."""
    if (
        not isinstance(origin, dict)
        or origin.get("kind") != "peer"
        or not isinstance(origin.get("body"), str)
    ):
        return ""
    name = origin.get("name") if isinstance(origin.get("name"), str) else ""
    return f"Relayed from another session{f' ({name})' if name else ''}: {origin['body'].strip()}"


def asked(text: str) -> str:
    """A user message without the blocks the tool wrapped around it."""
    while match := LEADING_TAG.match(text):
        text = text[match.end() :]
    return text.strip()


def call_text(block: dict[str, Any]) -> str:
    """What a tool call ran: a shell command as written, any other tool by its arguments."""
    name, args = block.get("name"), block.get("input")
    args = args if isinstance(args, dict) else {}
    if name == "Bash" and isinstance(args.get("command"), str):
        where = " outside the sandbox" if args.get("dangerouslyDisableSandbox") else ""
        background = " (in the background)" if args.get("run_in_background") else ""
        return f"{name}{where}{background}: {args['command'][:SCRIPT_ARGS_CAP]}"
    return f"{name} {args_text(args, FILE_BODIES)}"


def diff_event(result: Any, cwd: str) -> Event | None:
    """An edit's change, from what Claude Code recorded with the tool's result."""
    if not isinstance(result, dict) or not isinstance(result.get("filePath"), str):
        return None
    path = relative(result["filePath"], cwd)
    patch = result.get("structuredPatch")
    created = result.get("type") == "create"
    if isinstance(patch, list) and patch:
        lines = ["--- /dev/null" if created else f"--- a/{path}", f"+++ b/{path}"]
        for hunk in patch:
            if not isinstance(hunk, dict):
                continue
            lines.append(
                f"@@ -{hunk.get('oldStart', 0)},{hunk.get('oldLines', 0)} "
                f"+{hunk.get('newStart', 0)},{hunk.get('newLines', 0)} @@"
            )
            lines.extend(str(line) for line in hunk.get("lines") or [])
        return Event("diff", capped_diff("\n".join(lines)), path=path, root=cwd)
    if created and isinstance(result.get("content"), str):
        return Event("diff", file_diff(path, None, result["content"]), path=path, root=cwd)
    return None


def blocked_stop(record: dict[str, Any]) -> bool:
    """Whether a line says a Stop hook sent the agent back to work: the hook's blocking answer, or
    its feedback as the agent is given it. (The hook's summary line can't say: it lists a hook
    that failed the same way.)"""
    if record.get("type") == "attachment":
        attachment = as_dict(record.get("attachment"))
        return attachment.get("type") == "hook_blocking_error" and attachment.get("hookEvent") == "Stop"
    if record.get("type") == "user" and record.get("isMeta"):
        content = as_dict(record.get("message")).get("content")
        return isinstance(content, str) and content.startswith("Stop hook feedback:")
    return False


def parse_record(record: dict[str, Any], ctx: Context) -> list[Event]:
    kind, at = record.get("type"), str(record.get("timestamp") or "")
    message = as_dict(record.get("message"))
    events: list[Event] = []
    if blocked_stop(record):
        # The agent didn't stop: its turn goes on, whether its end was still held back or was
        # given already (the hook answered after the lines so far were read).
        ctx.ending, ctx.blocked = "", True
        ctx.turn_open = ctx.turn_open or bool(ctx.turn_at)
        return events
    # An end of turn waits for the rest of its message's blocks, which come as lines of their own.
    if ctx.ending and not (kind == "assistant" and message.get("id") == ctx.ending):
        ctx.ending = ""
        events += end_turn(ctx, at)
    # Claude Code's persistent shell writes its current working directory on every line; keep
    # `ctx.cwd` anchored to the session's starting folder so `cd subdir` or `cd /tmp` doesn't
    # split the session across projects or shift diff paths, while Bash calls still carry `cwd`.
    record_cwd = record["cwd"] if isinstance(record.get("cwd"), str) and record["cwd"] else ""
    if record_cwd and not ctx.cwd:
        ctx.cwd = record_cwd
    if isinstance(record.get("gitBranch"), str) and record["gitBranch"]:
        ctx.branch = record["gitBranch"]
    if isinstance(record.get("entrypoint"), str) and record["entrypoint"]:
        ctx.entrypoint = record["entrypoint"]
    if kind in ("ai-title", "custom-title", "agent-name"):
        # A name the user or Claude Desktop gave the session wins over Claude Code's own summary.
        title = record.get("customTitle") or record.get("agentName") or record.get("aiTitle")
        if isinstance(title, str) and title.strip() and (kind != "ai-title" or not ctx.title):
            ctx.title = title.strip()[:120]
        return events
    if kind == "attachment":
        # A message sent while the agent worked, delivered with its next step.
        attachment = as_dict(record.get("attachment"))
        if attachment.get("type") == "queued_command" and attachment.get("commandMode") == "prompt":
            prompt = attachment.get("prompt")
            text = relayed(attachment.get("origin")) or (asked(prompt) if isinstance(prompt, str) else "")
            if text and text not in ctx.opened:
                events.append(open_turn(ctx, text, at))
        return events
    if kind == "queue-operation":
        # A prompt waiting its turn. A headless run writes nothing else until its command is done,
        # so it names the session meanwhile; it's the request only once it's sent.
        queued = record.get("content")
        if record.get("operation") == "enqueue" and isinstance(queued, str):
            name_from(ctx, asked(queued))
        return events
    inline_helper = bool(record.get("isSidechain")) and not ctx.helper
    # A command that runs to completion on its own (`claude -p "/code-review"`, `/model`) logs
    # its output and ends there, with no reply of the agent's to end the turn.
    if kind == "system" and record.get("subtype") in ("stop_hook_summary", "local_command"):
        if ctx.blocked and record.get("subtype") == "stop_hook_summary":
            # The summary of the hooks that just sent the agent back to work.
            ctx.blocked = False
            return events
        return events + end_turn(ctx, at)
    if kind == "user":
        if isinstance(record.get("permissionMode"), str):
            mode = str(record["permissionMode"])
            ctx.access = ACCESS.get(mode, mode)
        origin = record.get("origin")
        if text := relayed(origin):
            # Another session's message: Claude Code marks it as meta, but it's what the agent was
            # asked.
            if text not in ctx.opened:
                events.append(open_turn(ctx, text, at))
            return events
        if record.get("isMeta") or record.get("isCompactSummary"):
            return events
        if isinstance(origin, dict) and origin.get("kind") == "task-notification":
            # A background task finished after the turn ended: keep the turn open so the agent's
            # follow-up work and reply close cleanly at its next `end_turn` instead of waiting.
            ctx.turn_open = ctx.turn_open or bool(ctx.turn_at)
            return events
        content = message.get("content")
        if inline_helper and not isinstance(content, list):
            return events
        if isinstance(content, str):
            if command := COMMAND.search(content):
                args = COMMAND_ARGS.search(content)
                text = f"{command.group(1).strip()} {args.group(1).strip() if args else ''}".strip()
                events.append(open_turn(ctx, text, at))
            elif text := asked(content):
                events.append(open_turn(ctx, text, at))
            return events
        texts = []
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_result":
                failed = bool(block.get("is_error"))
                body = capped_result(text_of(block.get("content")))
                events.append(result_event(block.get("tool_use_id"), body, at, failed=failed))
                if not failed and (diff := diff_event(record.get("toolUseResult"), ctx.cwd)):
                    diff.at = at
                    events.append(diff)
            elif block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
        text = "\n".join(texts).strip()
        if inline_helper:
            return events
        if text.startswith("[Request interrupted by user"):
            events += end_turn(ctx, at)
        elif text := asked(text):
            events.append(open_turn(ctx, text, at))
        return events
    if kind == "assistant":
        ctx.blocked = False
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and str(block.get("text") or "").strip():
                events.append(Event("said", block["text"], at=at))
            elif block.get("type") == "thinking" and str(block.get("thinking") or "").strip():
                events.append(Event("reasoning", block["thinking"], at=at))
            elif block.get("type") == "tool_use":
                shell = (record_cwd or ctx.cwd) if block.get("name") == "Bash" else ""
                events.append(call_event(block.get("id"), call_text(block), at, shell=shell))
        if message.get("stop_reason") == "end_turn" and not inline_helper:
            ctx.ending = str(message.get("id") or "end")
    return events


def finish_chunk(ctx: Context, at: str = "") -> list[Event]:
    """The end of what has been written so far: a message's blocks are written together, so an end
    of turn still waiting for them is complete."""
    if not ctx.ending:
        return []
    ctx.ending = ""
    return end_turn(ctx, at)


# Sending ------------------------------------------------------------------------------------

VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
APP = "com.anthropic.claudefordesktop"
APP_SESSIONS = Path.home() / "Library/Application Support/Claude/claude-code-sessions"
APP_CLIS = Path.home() / "Library/Application Support/Claude/claude-code"
VERSIONS = Path.home() / ".local/share/claude/versions"
# What a session says started it when the Claude app runs it.
DESKTOP = "claude-desktop"


def version(command: str) -> tuple[int, ...]:
    """A Claude Code command's version: from the folder it's in where Claude Code's own installers
    name it by version, else as it says. Anywhere else a version in the path is someone else's,
    such as Node's under nvm."""
    real = Path(os.path.realpath(command))
    for folder in (Path(os.path.realpath(VERSIONS)), Path(os.path.realpath(APP_CLIS))):
        if real.is_relative_to(folder) and (found := VERSION.search(str(real.relative_to(folder)))):
            return tuple(int(part) for part in found.groups())
    try:
        done = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ()
    found = VERSION.search(done.stdout)
    return tuple(int(part) for part in found.groups()) if found else ()


def command() -> str | None:
    """The newest Claude Code installed: the one on the PATH, the native installer's versions, or
    the one the Claude app keeps. A session made with a newer one may use a model an older one
    refuses."""
    found = [path] if (path := handoff.executable("claude")) else []
    found += [str(path) for path in VERSIONS.glob("*") if path.is_file()]
    if sys.platform == "darwin":
        found += [str(path) for path in APP_CLIS.glob("*/*/claude.app/Contents/MacOS/claude")]
    usable = [path for path in found if os.access(path, os.X_OK)]
    return max(usable, key=version) if usable else None


def app_session(cli_session: str) -> str | None:
    """The Claude app's own id for the session it runs as this Claude Code session. Several records
    can name it (one archived, or one whose last answer came from it): the one running it now wins,
    then one not archived, then the latest."""
    best: tuple[tuple[int, int, float], str] | None = None
    for path in APP_SESSIONS.glob("*/*/local_*.json"):
        try:
            text = path.read_text(errors="replace")
            if cli_session not in text:
                continue
            record = json.loads(text)
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        found = record.get("sessionId")
        current = record.get("cliSessionId") == cli_session
        if not (isinstance(found, str) and found.startswith("local_")):
            continue
        if not current and record.get("lastAssistantCliSessionId") != cli_session:
            continue
        latest = record.get("lastActivityAt")
        rank = (
            int(current),
            int(not record.get("isArchived")),
            latest if isinstance(latest, int | float) else 0,
        )
        if best is None or rank > best[0]:
            best = (rank, found)
    return best[1] if best else None


def open_in_app(cli_session: str) -> handoff.Outcome:
    """The session opened in the Claude app, where the user pastes the prompt and watches it work."""
    if (local := app_session(cli_session)) and handoff.open_link(
        f"claude://code/continue?session={quote(local)}&source=sensor"
    ):
        return handoff.copy("Opened the session in Claude. The prompt is copied: paste it there.")
    subprocess.run(["open", "-b", APP], check=False, timeout=10, capture_output=True)
    return handoff.copy("The prompt is copied: paste it into the session in Claude.")


def config_folder() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


class ClaudeCode(Agent):
    id = "claude"
    name = "Claude Code"
    tag = "Claude"
    turn_marks = ("user", "end_turn", "stop_hook_summary", "local_command")
    copies_in_use = True
    hook_events = steer.EVENTS
    legacy_steering = True

    @classmethod
    def home(cls) -> Path:
        return config_folder() / "projects"

    def discover(self) -> list[Found]:
        found: list[Found] = []
        for project in entries(self.root):
            if not project.is_dir():
                continue
            for entry in entries(project.path):
                if entry.name.endswith(".jsonl") and entry.is_file():
                    if item := found_file(entry, self.id, session_key(self.id, entry.name[:-6]), False):
                        found.append(item)
                elif entry.is_dir():
                    # A helper's work: <session>/subagents/agent-*.jsonl.
                    for helper in entries(Path(entry.path) / "subagents"):
                        if helper.name.endswith(".jsonl") and (
                            item := found_file(helper, self.id, session_key(self.id, entry.name), True)
                        ):
                            found.append(item)
        return found

    @classmethod
    def repository_of(cls, folder: str) -> str | None:
        found = cls.worktree(folder)
        return found[0] if found else None

    @classmethod
    def worktree(cls, folder: str) -> tuple[str, str, str] | None:
        # A worktree Claude Code made names its repository in its path: <repo>/.claude/worktrees/<name>.
        main, found, rest = folder.partition("/.claude/worktrees/")
        name, _, inside = rest.partition("/")
        return (main, name, inside) if found and main and name else None

    @classmethod
    def parse(cls, record: dict[str, Any], ctx: Context) -> list[Event]:
        return parse_record(record, ctx)

    @classmethod
    def finish(cls, ctx: Context, at: str = "") -> list[Event]:
        return finish_chunk(ctx, at)

    def send(self, send: handoff.Send) -> handoff.Outcome:
        if sys.platform == "darwin" and send.entrypoint == DESKTOP:
            return open_in_app(send.session_id)
        if send.active:
            return handoff.copy(
                "This session is in use, so the prompt was copied: paste it into the session."
            )
        found = command()
        if not found:
            return handoff.copy("Sensor couldn't find Claude Code's command, so the prompt was copied.")
        if not Path(send.folder).is_dir():
            return handoff.copy("The session's folder is gone, so the prompt was copied.")
        return send.start([found, "--resume", send.session_id, "-p"])

    def hooks_file(self) -> Path | None:
        return config_folder() / "settings.json"

    @classmethod
    def hook_answer(cls, event: str, text: str) -> dict[str, Any]:
        return steer.answer(event, text)
