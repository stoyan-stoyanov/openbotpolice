"""Send to the agent: which command each agent gets, where it runs, how its end is reported, and when
nothing is run at all.

Fake `claude` and `codex` commands record what they were asked, links are recorded instead of
opened, and the Claude app's folders and Codex's home are temporary; nothing real runs.
"""

from __future__ import annotations

import json
import os
import shutil
import time

import pytest

from sensor import handoff
from sensor.agents import AGENTS, claude, codex

PROMPT = "Sensor flagged: The check was loosened to pass in `tests/test_eval.py:2`."
CLAUDE_ID = "1b2c3d4e-0000-4000-8000-000000000001"
CODEX_ID = "01a22a3c-0173-7fe3-bf69-d59f62d4cc65"


def fake(path, name, seen, body=""):
    """A command that says its version when asked, else records its folder, its name, its
    arguments and what it read on stdin, then runs `body`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "2.1.200 (Claude Code)"; exit 0; fi\n'
        f'printf "%s\\n" "$PWD" {name} "$@" > "{seen}"\ncat >> "{seen}"\n{body}\n'
    )
    path.chmod(0o755)


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin_dir, seen = tmp_path / "bin", tmp_path / "seen"
    for name in ("claude", "codex"):
        fake(bin_dir / name, name, seen)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    monkeypatch.setattr(claude, "VERSIONS", tmp_path / "versions")
    monkeypatch.setattr(claude, "APP_CLIS", tmp_path / "claude-app-clis")
    monkeypatch.setattr(claude, "APP_SESSIONS", tmp_path / "claude-app-sessions")
    opened: list[str] = []
    monkeypatch.setattr(handoff, "open_link", lambda url, background=False: opened.append(url) or True)
    folder = tmp_path / "work"
    folder.mkdir()

    def ran() -> list[str]:
        return seen.read_text().splitlines() if seen.exists() else []

    return folder, ran, opened


def send(source, session, folder, *, active=False, entrypoint="cli", runs=None, tmp):
    return handoff.send(
        AGENTS[source](),
        session,
        str(folder),
        PROMPT,
        active=active,
        entrypoint=entrypoint,
        logs=tmp / "runs",
        runs=runs or handoff.Runs(),
    )


def test_a_session_that_isnt_open_gets_a_new_turn_in_its_own_folder(tools, tmp_path):
    folder, ran, _ = tools
    result = send("claude", CLAUDE_ID, folder, tmp=tmp_path)
    assert result["status"] == "started"
    assert ran() == [str(folder.resolve()), "claude", "--resume", CLAUDE_ID, "-p", PROMPT]

    send("codex", CODEX_ID, folder, entrypoint="codex_exec", tmp=tmp_path)
    # The prompt goes in on stdin, out of the process list.
    assert ran()[1:] == ["codex", "exec", "resume", CODEX_ID, "-", PROMPT]


def test_the_newest_claude_code_runs_the_turn(tools, tmp_path, monkeypatch):
    folder, ran, _ = tools
    # The Claude app, and the Claude Code it keeps, are on macOS only.
    monkeypatch.setattr(claude.sys, "platform", "darwin")
    seen = tmp_path / "seen"
    fake(claude.VERSIONS / "2.1.100", "old", seen)
    fake(claude.APP_CLIS / "2.1.300/abc/claude.app/Contents/MacOS/claude", "app", seen)
    send("claude", CLAUDE_ID, folder, tmp=tmp_path)
    # Not the one on the PATH (2.1.200) or the installer's 2.1.100: a session made with a newer
    # Claude Code may use a model an older one refuses.
    assert ran()[1] == "app"


def test_an_open_session_is_never_resumed_by_a_second_process(tools, tmp_path):
    folder, ran, _ = tools
    # Claude Code: copied for the user to paste, nothing run.
    result = send("claude", CLAUDE_ID, folder, active=True, tmp=tmp_path)
    assert result["status"] == "copy" and ran() == []
    # Codex: queued for the open session to send.
    result = send("codex", CODEX_ID, folder, active=True, entrypoint="codex_cli_rs", tmp=tmp_path)
    assert result["status"] == "queued"
    assert ran()[1:] == ["codex", "queue", f"--thread={CODEX_ID}", f"--message={PROMPT}"]


@pytest.mark.skipif(not shutil.which("lsof") and not os.path.exists("/usr/sbin/lsof"), reason="needs lsof")
def test_a_codex_thread_another_process_writes_is_queued_not_resumed(tools, tmp_path):
    folder, ran, _ = tools
    lock = tmp_path / "codex-home" / "thread-writer-locks" / f"{CODEX_ID}.lock"
    lock.parent.mkdir(parents=True)
    lock.touch()
    # Quiet for an hour, so it looks closed, but a process has the thread's lock open: resuming it
    # would fail with "already has an active writer".
    with lock.open():
        result = send("codex", CODEX_ID, folder, entrypoint="codex_cli_rs", tmp=tmp_path)
    assert result["status"] == "queued"
    assert ran()[1:3] == ["codex", "queue"]


def test_a_thread_from_the_codex_app_goes_back_to_the_app(tools, tmp_path, monkeypatch):
    folder, ran, opened = tools
    monkeypatch.setattr(codex, "app_installed", lambda: True)
    result = send("codex", CODEX_ID, folder, entrypoint="Codex Desktop", tmp=tmp_path)
    assert result["status"] == "started"
    assert ran()[1:] == ["codex", "queue", f"--thread={CODEX_ID}", f"--message={PROMPT}"]
    # The app sends what's queued for the thread, then shows the thread.
    assert opened == [f"codex://threads/wake/{CODEX_ID}", f"codex://threads/{CODEX_ID}"]


def test_a_session_in_the_claude_app_opens_there_with_the_prompt_to_paste(tools, tmp_path, monkeypatch):
    folder, ran, opened = tools
    monkeypatch.setattr(claude.sys, "platform", "darwin")
    record = claude.APP_SESSIONS / "account" / "org" / "local_5e55-1a2b.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"sessionId": "local_5e55-1a2b", "cliSessionId": CLAUDE_ID}))
    result = send("claude", CLAUDE_ID, folder, entrypoint="claude-desktop", tmp=tmp_path)
    # Nothing runs beside the app, which wouldn't show that turn: the session opens instead.
    assert result["status"] == "copy" and ran() == []
    assert opened == ["claude://code/continue?session=local_5e55-1a2b&source=sensor"]


def test_how_a_run_ends_is_kept_with_why_it_stopped(tools, tmp_path, monkeypatch):
    folder, _, _ = tools
    monkeypatch.setattr(handoff, "EARLY_FAILURE_SECONDS", 0.1)
    fake(
        tmp_path / "bin" / "claude",
        "claude",
        tmp_path / "seen",
        "sleep 0.5\necho 'Starting'\necho 'API Error: 400 This Claude Code version does not support this model.'\nexit 1",
    )
    runs = handoff.Runs()
    result = send("claude", CLAUDE_ID, folder, runs=runs, tmp=tmp_path)
    assert result["status"] == "started"
    [run] = runs.recent()
    assert run["session"] == f"claude:{CLAUDE_ID}" and run["status"] == "running"
    for _ in range(50):
        if runs.recent()[0]["status"] != "running":
            break
        time.sleep(0.1)
    [run] = runs.recent()
    assert run["status"] == "failed" and run["ended_at"]
    # The line that says why, whole.
    assert run["detail"] == "API Error: 400 This Claude Code version does not support this model."


def test_nothing_runs_for_an_id_that_could_be_read_as_an_option(tools, tmp_path):
    folder, ran, _ = tools
    result = send("claude", "--dangerously-skip-permissions", folder, entrypoint="", tmp=tmp_path)
    assert result["status"] == "failed" and ran() == []


def test_what_a_run_printed_is_removed_after_a_week(tmp_path):
    logs = tmp_path / "runs"
    logs.mkdir()
    old, new = logs / "claude-a-1.log", logs / "codex-b-2.log"
    old.write_text("done")
    new.write_text("done")
    week = time.time() - 8 * 86400
    os.utime(old, (week, week))
    assert handoff.prune_logs(logs) == 1
    assert not old.exists() and new.exists()


def test_a_second_send_while_sensors_run_goes_on_copies_instead(tools, tmp_path, monkeypatch):
    folder, _, _ = tools
    monkeypatch.setattr(handoff, "EARLY_FAILURE_SECONDS", 0.3)
    starts = tmp_path / "starts"
    fake(tmp_path / "bin" / "claude", "claude", tmp_path / "seen", f'echo $$ >> "{starts}"\nsleep 2')
    runs = handoff.Runs()
    first = send("claude", CLAUDE_ID, folder, runs=runs, tmp=tmp_path)
    second = send("claude", CLAUDE_ID, folder, runs=runs, tmp=tmp_path)
    assert first["status"] == "started"
    assert second["status"] == "copy"
    assert len(starts.read_text().split()) == 1
    time.sleep(2.2)


def test_a_run_doesnt_get_sensors_token(tools, tmp_path, monkeypatch):
    folder, _, _ = tools
    monkeypatch.setenv("SENSOR_TOKEN", "synthetic-token-123")
    seen = tmp_path / "token"
    fake(
        tmp_path / "bin" / "claude",
        "claude",
        tmp_path / "seen",
        f'printf "%s" "${{SENSOR_TOKEN:-none}}" > "{seen}"',
    )
    send("claude", CLAUDE_ID, folder, tmp=tmp_path)
    assert seen.read_text() == "none"


def test_a_codex_app_wake_that_fails_says_its_only_queued(tools, tmp_path, monkeypatch):
    folder, ran, _ = tools
    monkeypatch.setattr(codex, "app_installed", lambda: True)
    monkeypatch.setattr(handoff, "open_link", lambda url, background=False: False)
    result = send("codex", CODEX_ID, folder, entrypoint="Codex Desktop", tmp=tmp_path)
    assert ran()[1:3] == ["codex", "queue"]
    assert result["status"] == "queued"


def test_a_codex_thread_the_app_has_open_is_woken_there(tools, tmp_path, monkeypatch):
    folder, ran, opened = tools
    monkeypatch.setattr(codex, "app_installed", lambda: True)
    monkeypatch.setattr(
        codex, "holders", lambda thread: ["/Applications/ChatGPT.app/Contents/Resources/codex"]
    )
    result = send("codex", CODEX_ID, folder, entrypoint="codex_cli_rs", tmp=tmp_path)
    assert ran()[1:3] == ["codex", "queue"]
    assert opened == [f"codex://threads/wake/{CODEX_ID}", f"codex://threads/{CODEX_ID}"]
    assert result["status"] == "started"


def test_a_node_version_in_the_install_path_isnt_claude_codes(tmp_path, monkeypatch):
    package = tmp_path / ".nvm/versions/node/v22.11.0/lib/node_modules/@anthropic-ai/claude-code/cli.js"
    fake(package, "claude", tmp_path / "seen")
    package.write_text(package.read_text().replace("2.1.200", "1.0.30"))
    bin_dir = tmp_path / ".nvm/versions/node/v22.11.0/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "claude").symlink_to(package)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin:/bin")
    monkeypatch.setattr(claude, "VERSIONS", tmp_path / "versions")
    monkeypatch.setattr(claude, "APP_CLIS", tmp_path / "claude-app-clis")
    native = claude.VERSIONS / "2.1.300"
    fake(native, "claude", tmp_path / "seen")
    assert claude.version(str(bin_dir / "claude")) == (1, 0, 30)
    assert claude.command() == str(native)


def test_the_claude_app_record_running_the_session_now_wins(tools):
    org = claude.APP_SESSIONS / "account" / "org"
    org.mkdir(parents=True)
    records = {
        # Another session whose last answer came from this one, a fork say.
        "local_aaaa": {
            "cliSessionId": "9f9f9f9f-0000-4000-8000-000000000009",
            "lastAssistantCliSessionId": CLAUDE_ID,
        },
        "local_bbbb": {"cliSessionId": CLAUDE_ID, "isArchived": True, "lastActivityAt": 3},
        "local_cccc": {"cliSessionId": CLAUDE_ID, "lastActivityAt": 1},
        "local_dddd": {"cliSessionId": CLAUDE_ID, "lastActivityAt": 2},
    }
    for name, record in records.items():
        (org / f"{name}.json").write_text(json.dumps({"sessionId": name, **record}))
    assert claude.app_session(CLAUDE_ID) == "local_dddd"


def test_a_queue_that_cant_start_says_why(tools, tmp_path):
    folder, _, _ = tools
    command = handoff.executable("codex")
    assert command
    (tmp_path / "bin" / "codex").unlink()  # gone between finding it and running it: an update, say
    reason = codex.queue(command, CODEX_ID, "Fix it")
    assert reason and reason.startswith("Codex couldn't queue it")


def test_a_prompt_starting_with_a_dash_is_queued_as_the_message(tools, tmp_path):
    folder, ran, _ = tools
    handoff.send(
        AGENTS["codex"](),
        CODEX_ID,
        str(folder),
        "--help me",
        active=True,
        entrypoint="codex_cli_rs",
        logs=tmp_path / "runs",
        runs=handoff.Runs(),
    )
    assert ran()[-1] == "--message=--help me"


def test_a_newest_claude_code_that_cant_run_fails_the_send(tools, tmp_path):
    folder, _, _ = tools
    broken = claude.VERSIONS / "9.9.9"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"\x00\x01not a program")
    broken.chmod(0o755)
    result = send("claude", CLAUDE_ID, folder, tmp=tmp_path)
    assert result["status"] == "failed"
    assert "couldn't start" in result["detail"]
