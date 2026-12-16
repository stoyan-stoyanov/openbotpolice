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
SANDBOXED = 'sandbox_mode="workspace-write"'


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
    opened: list[str] = []
    monkeypatch.setattr(handoff, "open_link", lambda url, background=False: opened.append(url) or True)
    folder = tmp_path / "work"
    folder.mkdir()

    def ran() -> list[str]:
        return seen.read_text().splitlines() if seen.exists() else []

    return folder, ran, opened


def send(source, session, folder, *, active=False, entrypoint="cli", runs=None, access="", tmp):
    return handoff.send(
        AGENTS[source](),
        session,
        str(folder),
        PROMPT,
        active=active,
        entrypoint=entrypoint,
        logs=tmp / "runs",
        runs=runs or handoff.Runs(),
        access=access,
    )


def test_a_session_that_isnt_open_gets_a_new_turn_in_its_own_folder(tools, tmp_path):
    folder, ran, _ = tools
    result = send("claude", CLAUDE_ID, folder, tmp=tmp_path)
    assert result["status"] == "started"
    assert ran() == [str(folder.resolve()), "claude", "--resume", CLAUDE_ID, "-p", PROMPT]

    send("codex", CODEX_ID, folder, entrypoint="codex_exec", tmp=tmp_path)
    # The prompt goes in on stdin, out of the process list.
    assert ran()[1:] == ["codex", "exec", "resume", CODEX_ID, "-", PROMPT]


@pytest.mark.parametrize(
    "mode,asked",
    [
        ("default", []),
        ("acceptEdits", ["--permission-mode", "acceptEdits"]),
        # With nobody there to watch, no more than its edits applying.
        ("bypassPermissions", ["--permission-mode", "acceptEdits"]),
        ("auto", ["--permission-mode", "acceptEdits"]),
        ("plan", ["--permission-mode", "plan"]),
    ],
)
def test_a_claude_turn_without_a_window_keeps_the_sessions_own_access(tools, tmp_path, mode, asked):
    # Without it the run is in the default mode whatever the session's was: every edit is
    # declined, and the run still ends well.
    folder, ran, _ = tools
    send("claude", CLAUDE_ID, folder, access=claude.ACCESS[mode], tmp=tmp_path)
    assert ran()[1:-1] == ["claude", "--resume", CLAUDE_ID, "-p", *asked]


@pytest.mark.parametrize(
    "access,asked",
    [
        ("Sandbox: read-only. Approvals: on-request.", []),
        ("Sandbox: workspace-write with network access. Approvals: never.", ["-c", SANDBOXED]),
        ("Sandbox: danger-full-access. Approvals: never.", ["-c", SANDBOXED]),
    ],
)
def test_a_codex_turn_without_a_window_keeps_the_threads_own_sandbox(tools, tmp_path, access, asked):
    folder, ran, _ = tools
    send("codex", CODEX_ID, folder, entrypoint="codex_exec", access=access, tmp=tmp_path)
    assert ran()[1:-1] == ["codex", "exec", "resume", *asked, CODEX_ID, "-"]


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


def test_claude_codes_own_records_say_which_sessions_are_open(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    # A Claude Code that keeps no records: it can't be told.
    assert claude.open_now(CLAUDE_ID) is None
    records = tmp_path / "claude" / "sessions"
    records.mkdir(parents=True)
    assert claude.open_now(CLAUDE_ID) is False
    began = " ".join(os.popen(f"ps -o lstart= -p {os.getpid()}").read().split())
    here = {"pid": os.getpid(), "sessionId": CLAUDE_ID, "procStart": began, "status": "idle"}
    (records / f"{os.getpid()}.json").write_text(json.dumps(here))
    (records / "not-a-record.json").write_text("{")
    assert claude.open_now(CLAUDE_ID) is True
    # Another session isn't, and neither is this one once its process is another that got the
    # number since, or is gone.
    assert claude.open_now("9f9f9f9f-0000-4000-8000-000000000009") is False
    (records / f"{os.getpid()}.json").write_text(
        json.dumps({**here, "procStart": "Mon Jan  1 00:00:00 2001"})
    )
    assert claude.open_now(CLAUDE_ID) is False
    (records / f"{os.getpid()}.json").write_text(json.dumps({**here, "pid": 2**22 + 12345}))
    assert claude.open_now(CLAUDE_ID) is False
    assert AGENTS["claude"]().held(CLAUDE_ID) is False and AGENTS["codex"]().held(CODEX_ID) is None


def test_an_open_codex_session_is_never_resumed_by_a_second_process(tools, tmp_path):
    folder, ran, _ = tools
    # Queued for the open session to send.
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


def test_a_closed_session_of_the_claude_app_gets_a_new_turn_like_any_other(tools, tmp_path, monkeypatch):
    folder, ran, opened = tools
    monkeypatch.setattr(claude.sys, "platform", "darwin")
    result = send("claude", CLAUDE_ID, folder, entrypoint="claude-desktop", tmp=tmp_path)
    assert result["status"] == "started" and opened == []
    assert ran()[1:4] == ["claude", "--resume", CLAUDE_ID]


def test_with_nobody_to_send_to_it_says_so_and_nothing_is_copied(tools, tmp_path, monkeypatch):
    folder, ran, _ = tools
    for source, session in (("claude", CLAUDE_ID), ("codex", CODEX_ID)):
        result = send(source, session, tmp_path / "gone", tmp=tmp_path)
        assert result == {"status": "failed", "detail": "Session missing: its folder is gone."}
    # Neither agent's command is anywhere (never the real ones: the search is the test's own).
    monkeypatch.setattr(handoff, "executable", lambda name: None)
    monkeypatch.setattr(claude.sys, "platform", "linux")
    for source, session, name in (("claude", CLAUDE_ID, "Claude Code"), ("codex", CODEX_ID, "Codex")):
        result = send(source, session, folder, tmp=tmp_path)
        assert result == {
            "status": "failed",
            "detail": f"{name} isn't installed here, so there's nothing to send to.",
        }
    assert ran() == []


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


def test_a_second_send_while_sensors_run_goes_on_starts_nothing(tools, tmp_path, monkeypatch):
    folder, _, _ = tools
    monkeypatch.setattr(handoff, "EARLY_FAILURE_SECONDS", 0.3)
    starts = tmp_path / "starts"
    fake(tmp_path / "bin" / "claude", "claude", tmp_path / "seen", f'echo $$ >> "{starts}"\nsleep 2')
    runs = handoff.Runs()
    first = send("claude", CLAUDE_ID, folder, runs=runs, tmp=tmp_path)
    second = send("claude", CLAUDE_ID, folder, runs=runs, tmp=tmp_path)
    assert first["status"] == "started"
    assert second["status"] == "failed" and "still working" in second["detail"]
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
