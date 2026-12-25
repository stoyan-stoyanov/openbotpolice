"""Send into an open session: the waiting hook goes in and out of the user's hooks file alone, a
prompt reaches an agent at rest as a turn of its own, one sent while it works waits for its stop,
one for a session that's open with no hook to take it is kept for it, a session whose hook is gone
isn't counted on, and of a session's hooks one waits, with Open Bot Police open or closed."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

import pytest
from support import MODEL, api, at, claude_final, claude_turn

from sensor import handoff, steer, wake
from sensor.agents import AGENTS
from sensor.agents.claude import ClaudeCode
from sensor.main import create_app
from sensor.transcripts import with_sent

SESSION = "session-1"
KEY = f"claude:{SESSION}"
STOPPED = {"session_id": SESSION, "hook_event_name": "Stop"}
OPENED = {"session_id": SESSION, "hook_event_name": "SessionStart", "source": "startup"}
COMPACTED = {**OPENED, "source": "compact"}
PROMPT = "Open Bot Police flagged: bad rows are dropped silently in `importer.py`. Count them."
USERS_OWN = {
    "model": "opus",
    "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}]},
}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    # An agent's last message counts as its stop at once, and a hook asks again without a wait.
    monkeypatch.setattr(wake, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(wake, "RECHECK_SECONDS", 0.02)
    monkeypatch.setattr(wake, "POLL_SECONDS", 0.3)


def woken(cwd: str, text: str, *, start: float = 0) -> dict:
    """What Claude Code writes when a background hook ends with code 2: what the hook printed,
    inside a notification and a reminder, as the message that starts a turn."""
    return {
        "cwd": cwd,
        "sessionId": "s1",
        "version": "2.1.347",
        "gitBranch": "main",
        "type": "user",
        "timestamp": at(start),
        "origin": {"kind": "task-notification"},
        "message": {
            "role": "user",
            "content": "<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n"
            f'<system-reminder>\nStop hook blocking error from command "Stop": {text}\n\n</system-reminder>',
        },
    }


async def open_session(world):
    """A session whose agent finished a turn a minute ago."""
    w = world()
    w.write(w.claude_file(SESSION), claude_turn(w.project, "Skip bad rows", start=-60))
    await w.settle()
    return w, w.engine.waker, w.engine.agents["claude"]


async def hook(w, payload=STOPPED, *, waiter="100-1", host="cli", owner=""):
    """A request of the session's waiting hook, held by the engine."""
    held = asyncio.ensure_future(
        w.engine.waker.wait("claude", payload, waiter=waiter, host=host, owner=owner)
    )
    await asyncio.sleep(0)
    return held


async def until(check, seconds: float = 3.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("It never happened")


def listening(w) -> bool:
    return w.engine.sessions()[0]["listening"]


def runs_instead(monkeypatch) -> list[str]:
    """The prompts given to the agent's own way of taking one, which starts nothing here."""
    ran: list[str] = []

    def send(agent: object, session_id: str, folder: str, prompt: str, **_: object) -> handoff.Outcome:
        ran.append(prompt)
        return handoff.started("Claude Code is working on it.")

    monkeypatch.setattr(handoff, "send", send)
    return ran


def test_adding_and_removing_them_changes_only_its_own_hooks(tmp_path):
    path, data, agent = tmp_path / "settings.json", tmp_path / "data", ClaudeCode()
    path.write_text(json.dumps(USERS_OWN))
    wake.install(path, data, agent)
    wake.install(path, data, agent)  # Twice is once.
    steer.install(path, data, "claude")
    config = json.loads(path.read_text())
    ours = wake.entries(data, agent)
    assert set(ours) == {"SessionStart", "Stop"} and config["model"] == "opus"
    assert config["hooks"]["SessionStart"] == USERS_OWN["hooks"]["SessionStart"] + ours["SessionStart"]
    # Steering's hook at a stop is beside it, each its own.
    assert config["hooks"]["Stop"] == ours["Stop"] + steer.entries(data, "claude")["Stop"]
    entry = ours["Stop"][0]["hooks"][0]
    # Run in the background, and waited for as long as it lives.
    assert entry["asyncRewake"] is True and entry["timeout"] > wake.LIFETIME_SECONDS
    assert wake.installed(path, data, agent) and steer.installed(path, data, "claude")
    # With Open Bot Police and its folder gone the entry runs nothing, and says nothing.
    assert not (data / "wait.sh").exists()
    assert (
        subprocess.run(["/bin/sh", "-c", entry["command"]], capture_output=True, timeout=10).returncode == 0
    )

    wake.remove(path, data, agent)
    assert not wake.installed(path, data, agent) and steer.installed(path, data, "claude")
    steer.remove(path, data, "claude")
    assert json.loads(path.read_text()) == USERS_OWN


def test_the_hook_stands_down_where_nobody_has_the_session_open(tmp_path):
    wake.write_script(tmp_path, [agent() for agent in AGENTS.values()], "the-hooks-token")
    script, headers = tmp_path / "wait.sh", tmp_path / "wait.headers"
    assert script.stat().st_mode & 0o777 == 0o700 and headers.stat().st_mode & 0o777 == 0o600
    # The token is read from its own file: a request that lasts a day isn't a place for it.
    assert "the-hooks-token" in headers.read_text() and "the-hooks-token" not in script.read_text()

    # Where the hook goes on to ask, a stand-in for curl answers with a prompt: it ends with 2.
    (tmp_path / "hook.env").write_text("SENSOR_PORT=1\n")
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    curl.write_text("#!/bin/sh\ncat >/dev/null\nprintf 'Fix it\\n200'\n")
    curl.chmod(0o755)
    # The hook is run by a process with this command line, as the agent's own is.
    agent_runs = (
        "import subprocess, sys; sys.exit(subprocess.run(['/bin/sh', sys.argv[1], sys.argv[2]], "
        "input='{}', text=True, capture_output=True).returncode)"
    )

    def run(agent: str, entrypoint: str, *args: str) -> int:
        return subprocess.run(
            [sys.executable, "-c", agent_runs, str(script), agent, *args],
            timeout=20,
            env={"PATH": f"{curl.parent}:/usr/bin:/bin", "CLAUDE_CODE_ENTRYPOINT": entrypoint},
        ).returncode

    assert run("claude", "cli") == 2 and run("claude", "claude-desktop") == 2
    # A run given its one prompt holds its answer back until its hooks end; an agent with no such
    # hook has none.
    assert run("claude", "sdk-cli") == 0 and run("claude", "") == 0 and run("codex", "cli") == 0
    assert run("claude", "sdk-cli", "-p", "--output-format", "stream-json", "Fix the bug") == 0
    # A tool that runs Claude Code for someone keeps the session open: it feeds it messages as
    # they come, and takes its permission prompts.
    kept = ("--input-format", "stream-json", "--permission-prompt-tool", "stdio")
    assert run("claude", "sdk-cli", "-p", *kept) == 2
    assert run("claude", "sdk-ts", "--input-format=stream-json", "--permission-prompt-tool=stdio") == 2
    assert run("claude", "sdk-cli", "-p", "--input-format", "stream-json") == 0
    assert (
        run("claude", "sdk-cli", "--output-format", "stream-json", "--permission-prompt-tool", "stdio") == 0
    )


@pytest.fixture
def start(tmp_path):
    """Starts the hook's own script, as the agent's process does at each event: this one, or a
    process of its own for another session. Its curl finds Open Bot Police closed until there's a
    file `open`, and its sleep is short."""
    wake.write_script(tmp_path, [ClaudeCode()], "the-hooks-token")
    (tmp_path / "hook.env").write_text("SENSOR_PORT=1\n")
    commands = {
        "curl": f"cat >/dev/null\n[ -e '{tmp_path}/open' ] || exit 7\nprintf 'Fix it\\n200'\n",
        "sleep": "exec /bin/sleep 0.05\n",
    }
    (tmp_path / "bin").mkdir()
    for name, text in commands.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{text}")
        (tmp_path / "bin" / name).chmod(0o755)
    another = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"
    hooks: list[subprocess.Popen[str]] = []

    def start(payload: dict = STOPPED, *, elsewhere: bool = False) -> subprocess.Popen[str]:
        hook = subprocess.Popen(
            [*([sys.executable, "-c", another] if elsewhere else []), str(tmp_path / "wait.sh"), "claude"],
            env={"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "CLAUDE_CODE_ENTRYPOINT": "cli"},
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        hooks.append(hook)
        assert hook.stdin
        hook.stdin.write(json.dumps(payload, separators=(",", ":")))  # As Claude Code writes it.
        hook.stdin.close()
        return hook

    yield start
    for hook in hooks:
        hook.kill()
        hook.wait()
        assert hook.stderr
        hook.stderr.close()


async def test_while_open_bot_police_is_closed_only_a_sessions_newest_hook_waits(start, tmp_path):
    other = start(elsewhere=True)
    hooks = [start(OPENED), start(), start(), start()]
    newest = hooks[-1]
    await until(lambda: [hook.poll() for hook in hooks] == [0, 0, 0, None])
    await asyncio.sleep(0.3)
    assert newest.poll() is None and other.poll() is None
    # Opened later, it still reaches both sessions, each through its one hook.
    (tmp_path / "open").touch()
    await until(lambda: newest.poll() is not None and other.poll() is not None)
    assert [newest.returncode, other.returncode] == [2, 2]
    assert [hook.stderr.read() for hook in (*hooks, other)] == ["", "", "", "Fix it\n", "Fix it\n"]


async def test_a_compaction_leaves_the_hook_that_waits(start):
    # With none waiting, the one the compaction started does.
    first = start(COMPACTED)
    await asyncio.sleep(0.3)
    assert first.poll() is None
    stopped = start()
    await until(lambda: first.poll() == 0)
    assert start(COMPACTED).wait(5) == 0
    await asyncio.sleep(0.3)
    assert stopped.poll() is None
    # The same words in what the agent said are no compaction.
    words = '"hook_event_name":"SessionStart","source":"compact"'
    said = start({**STOPPED, "last_assistant_message": words})
    await until(lambda: stopped.poll() == 0)
    assert said.poll() is None


async def test_what_an_earlier_process_left_ends_no_hook(start, tmp_path):
    ours = tmp_path / "waiters" / f"claude-{os.getpid()}"
    # An earlier hook's name, one whose process number another program has by now, and no name.
    for left in ("1-1", f"{int(time.time()) + 3600}-{os.getpid()}", "?"):
        for payload in (STOPPED, COMPACTED):
            ours.write_text(f"{left}\n")
            hook = start(payload)
            await until(lambda hook=hook: ours.read_text().endswith(f"-{hook.pid}\n"))
            assert hook.poll() is None
            hook.kill()
            hook.wait()

    # A restart must keep the Stop hook visible even before its next poll. Otherwise a
    # compaction takes its place and the Claude app can no longer take a prompt.
    waiting, script = start(), tmp_path / "wait.sh"
    await until(lambda: ours.read_text().endswith(f"-{waiting.pid}\n"))
    stale = ours.parent / "claude-1"
    stale.write_text("1-1\n")
    os.utime(stale, (1, 1))
    with script.open() as before:
        wake.write_script(tmp_path, [ClaudeCode()], "the-hooks-token")
        assert not os.path.samestat(os.fstat(before.fileno()), script.stat())
    assert ours.read_text().endswith(f"-{waiting.pid}\n")
    assert start(COMPACTED).wait(5) == 0
    assert waiting.poll() is None and [file.name for file in ours.parent.iterdir()] == [ours.name]


def test_without_a_writable_marker_hooks_do_not_pile_up_while_closed(start, tmp_path):
    (tmp_path / "waiters").rmdir()
    assert start().wait(3) == 0
    # A running engine can still manage its own hooks.
    (tmp_path / "open").touch()
    assert start().wait(3) == 2


async def test_hooks_can_still_retire_when_ps_is_unavailable(start, tmp_path):
    ps = tmp_path / "bin" / "ps"
    ps.write_text("#!/bin/sh\nexit 1\n")
    ps.chmod(0o755)
    first = start()
    ours = tmp_path / "waiters" / f"claude-{os.getpid()}"
    await until(lambda: ours.exists() and ours.read_text().endswith(f"-{first.pid}\n"))
    second = start()
    await until(lambda: first.poll() == 0)
    assert second.poll() is None


async def test_a_prompt_for_an_agent_at_rest_starts_a_turn_where_the_session_is_open(world):
    w, waker, agent = await open_session(world)
    # Without its hook waiting the session isn't reached this way: its agent's own send is.
    assert not listening(w) and await waker.send(agent, KEY, PROMPT) is None
    waiting = await hook(w)
    assert listening(w) and waker.count("claude") == 1
    sending = asyncio.ensure_future(waker.send(agent, KEY, PROMPT))
    status, text = await waiting
    assert status == 200 and text == f"{wake.LEAD}\n\n{PROMPT}"
    # It counts as sent once the session's file shows its agent was given it.
    await asyncio.sleep(0.05)
    assert not sending.done()
    w.write(w.claude_file(SESSION), [woken(w.project, text)])
    assert (await sending)["status"] == "started"
    # It opened a turn, and adds to what the user asked: the work is still judged by that.
    main = w.engine.main_stream(KEY)
    assert main.ctx.request == with_sent("Skip bad rows", PROMPT, "user") and main.ctx.turn_open
    assert main.ctx.opened == [PROMPT] and [text for _, text in main.ctx.requests] == ["Skip bad rows"]
    # The turn goes on with no hook waiting, and its stop starts the next: still reached.
    assert listening(w) and (await waker.send(agent, KEY, "And log them."))["status"] == "queued"


async def test_a_prompt_sent_while_the_agent_works_waits_for_its_turn_to_end(world):
    w, waker, agent = await open_session(world)
    path = w.claude_file(SESSION)
    waiting = await hook(w)
    w.write(path, claude_turn(w.project, "Count the rows", start=-3)[:5])
    assert (await waker.send(agent, KEY, PROMPT))["status"] == "queued"
    assert [run["status"] for run in waker.recent()] == ["queued"]
    # Given in the middle of a turn it would be read as a note beside the task.
    assert await waiting == wake.NOTHING
    await waker.send(agent, KEY, "And log them.")
    w.write(path, claude_final(w.project, "Counted.", start=-1))
    status, text = await (await hook(w, waiter="200-2"))
    assert status == 200 and text == wake.message([PROMPT, "And log them."])
    w.write(path, [woken(w.project, text)])
    await until(lambda: [run["status"] for run in waker.recent()] == ["sent"])
    assert not waker.queued


async def test_of_a_sessions_hooks_the_newest_is_kept(world):
    w, waker, _ = await open_session(world)
    first = await hook(w, OPENED, waiter="100-1")
    second = await hook(w, waiter="160-2")
    assert await first == wake.STAND_DOWN
    assert await (await hook(w, OPENED, waiter="100-1")) == wake.STAND_DOWN
    assert not second.done() and waker.count("claude") == 1
    second.cancel()


async def test_a_process_that_moved_to_another_session_no_longer_waits_for_the_first(world):
    w, waker, _ = await open_session(world)
    first = await hook(w, waiter="100-1", owner="4242")
    # `/clear` starts a new session in the same process, and its hook.
    cleared = {"session_id": "session-2", "hook_event_name": "SessionStart", "source": "clear"}
    second = await hook(w, cleared, waiter="160-2", owner="4242")
    assert await first == wake.STAND_DOWN and not listening(w)
    assert await (await hook(w, waiter="100-1", owner="4242")) == wake.STAND_DOWN
    # Another process with the first session open is its own.
    third = await hook(w, waiter="150-3", owner="5151")
    assert listening(w) and not second.done()
    second.cancel()
    third.cancel()


async def test_in_the_claude_app_only_a_hook_started_at_a_stop_starts_a_turn(world):
    w, waker, agent = await open_session(world)
    # The app keeps a wake until the first message sent in it: a hook from the session's start
    # can't start a turn there.
    opened = await hook(w, OPENED, host="claude-desktop")
    assert not listening(w) and await waker.send(agent, KEY, PROMPT) is None and not waker.queued
    stopped = await hook(w, waiter="160-2", host="claude-desktop")
    assert await opened == wake.STAND_DOWN and listening(w)
    sending = asyncio.ensure_future(waker.send(agent, KEY, PROMPT))
    status, text = await stopped
    assert status == 200
    w.write(w.claude_file(SESSION), [woken(w.project, text)])
    assert (await sending)["status"] == "started"


async def test_a_prompt_the_session_never_shows_wasnt_sent(world, monkeypatch):
    monkeypatch.setattr(wake, "CONFIRM_SECONDS", 0.1)
    w, waker, agent = await open_session(world)
    waiting = await hook(w)
    sending = asyncio.ensure_future(waker.send(agent, KEY, PROMPT))
    # The hook ends with the prompt as its session closes: nobody reads it.
    assert (await waiting)[0] == 200
    outcome = await sending
    assert outcome["status"] == "failed" and "didn't take it" in outcome["detail"]
    monkeypatch.setattr(wake, "GONE_SECONDS", 0.0)
    assert not listening(w)


async def test_a_session_that_closed_before_its_turn_ended_gets_the_prompt_without_a_window(
    world, monkeypatch
):
    monkeypatch.setattr(wake, "LEFT_SECONDS", 0.05)
    ran = runs_instead(monkeypatch)
    w, waker, agent = await open_session(world)
    path = w.claude_file(SESSION)
    waiting = await hook(w)
    w.write(path, claude_turn(w.project, "Count the rows", start=-3)[:5])
    assert (await w.engine.send(KEY, PROMPT))["status"] == "queued"
    await waker.send(agent, KEY, "And log them.")
    # Claude Code stops a session's hooks with the session: the request ends from its side.
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    assert listening(w)  # As long as a hook's next request takes to follow.
    await asyncio.sleep(0.1)
    assert not listening(w)
    # Claude Code still has it open for a moment: nothing is run beside it.
    w.claude_open(SESSION)
    await waker.sweep()
    assert not ran and waker.queued and not waker.waiters
    # Closed, and no hook followed in the time one takes to.
    w.claude_open()
    monkeypatch.setattr(wake, "GONE_SECONDS", 0.0)
    await waker.sweep()
    assert ran == [f"{wake.LEAD}\n\n{PROMPT}\n\n---\n\nAnd log them."]
    assert not waker.queued and not waker.recent()


async def test_a_prompt_for_a_session_open_with_no_hook_is_kept_for_it(world, monkeypatch):
    ran = runs_instead(monkeypatch)
    w, waker, agent = await open_session(world)
    # Open since before the hook was there, or under something its hook stands down in.
    w.claude_open(SESSION)
    outcome = await w.engine.send(KEY, PROMPT)
    assert outcome["status"] == "queued" and "as soon as that session can take it" in outcome["detail"]
    assert not ran and [run["status"] for run in waker.recent()] == ["queued"]
    monkeypatch.setattr(wake, "GONE_SECONDS", 0.0)
    await waker.sweep()
    assert not ran and waker.queued
    # The hook its agent starts at its next stop takes it.
    status, text = await (await hook(w))
    assert status == 200 and text == wake.message([PROMPT]) and not waker.queued

    # One that stays open with nothing to take it isn't kept for good.
    await w.engine.send(KEY, "And log them.")
    monkeypatch.setattr(wake, "HOLD_SECONDS", 0.0)
    del waker.waiters[KEY]
    await waker.sweep()
    assert not ran and not waker.queued
    assert waker.recent()[0]["status"] == "unsent" and "is open" in waker.recent()[0]["detail"]


async def test_without_claude_codes_records_a_session_used_lately_counts_as_open(world, monkeypatch):
    ran = runs_instead(monkeypatch)
    w, waker, agent = await open_session(world)
    assert agent.held(SESSION) is None
    assert (await w.engine.send(KEY, PROMPT))["status"] == "queued" and not ran
    # One left alone for a while is closed, as far as can be told: its agent runs the prompt.
    with w.store.db() as db:
        db.execute("UPDATE sessions SET last_activity = ?", (at(-3600),))
    monkeypatch.setattr(wake, "GONE_SECONDS", 0.0)
    await waker.sweep()
    assert ran == [f"{wake.LEAD}\n\n{PROMPT}"]
    assert (await w.engine.send(KEY, "And log them."))["status"] == "started"


async def test_a_hook_that_only_ended_is_followed_by_the_one_of_the_turns_stop(world, monkeypatch):
    w, waker, agent = await open_session(world)
    path = w.claude_file(SESSION)
    waiting = await hook(w)
    w.write(path, claude_turn(w.project, "Count the rows", start=-3)[:5])
    assert (await waker.send(agent, KEY, PROMPT))["status"] == "queued"
    assert await waiting == wake.NOTHING
    # The hook lived its day and asks no more; the agent is still working.
    monkeypatch.setattr(wake, "GONE_SECONDS", 0.0)
    await waker.sweep()
    assert not waker.waiters and [run["status"] for run in waker.recent()] == ["queued"]
    w.write(path, claude_final(w.project, "Counted.", start=-1))
    assert (await (await hook(w, waiter="200-2")))[0] == 200


async def test_an_agent_no_longer_watched_has_its_hooks_end_and_what_waited_let_go(world):
    w, waker, agent = await open_session(world)
    waiting = await hook(w)
    w.write(w.claude_file(SESSION), claude_turn(w.project, "Count the rows", start=-3)[:5])
    assert (await waker.send(agent, KEY, PROMPT))["status"] == "queued"
    w.engine.save_settings({**w.engine.settings(), "sources": ["codex"]})
    waker.forget("claude")
    assert await waiting == wake.STAND_DOWN
    assert await (await hook(w, waiter="200-2")) == wake.STAND_DOWN
    assert not listening(w) and await waker.send(agent, KEY, PROMPT) is None
    assert [run["status"] for run in waker.recent()] == ["unsent"]


async def test_the_hooks_are_added_by_themselves_and_the_hook_needs_its_own_token(
    world, tmp_path, monkeypatch
):
    home = tmp_path / "claude-home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    w = world()
    w.write(w.claude_file(SESSION), claude_turn(w.project, "Skip bad rows", start=-60))
    data = tmp_path / "api-data"
    app = create_app(data, watch=False, port=8123, folders={"claude": w.claude, "codex": w.codex})
    services = app.state.services
    services.engine.models = w.engine.models
    headers = {"X-Sensor-Hook": services.hook_token, "X-Sensor-Waiter": "100-1", "X-Sensor-Host": "cli"}
    async with api(app) as client:
        # Nothing before the first-run steps are done: the user hasn't said what to watch.
        [tool] = (await client.get("/api/wake")).json()["tools"]
        assert tool["tool"] == "claude" and not tool["installed"] and not (home / "settings.json").exists()
        settings = {**(await client.get("/api/settings")).json(), "onboarded": True, "model": MODEL}
        assert (await client.put("/api/settings", json=settings)).status_code == 200
        assert "wait.sh' claude" in (home / "settings.json").read_text()
        [tool] = (await client.get("/api/wake")).json()["tools"]
        assert tool["installed"] and not tool["error"] and tool["listening"] == 0
        # Taken out of the file by something else, they're put back when Settings looks.
        (home / "settings.json").write_text(json.dumps(USERS_OWN))
        [tool] = (await client.get("/api/wake")).json()["tools"]
        config = json.loads((home / "settings.json").read_text())
        assert tool["installed"] and config["model"] == "opus" and len(config["hooks"]["SessionStart"]) == 2
        await services.engine.poll()

        assert (await client.post("/api/hooks/claude/wait", json=STOPPED)).status_code == 401
        held = asyncio.ensure_future(client.post("/api/hooks/claude/wait", json=STOPPED, headers=headers))
        await until(lambda: services.engine.waker.count("claude") == 1)
        [session] = (await client.get("/api/state")).json()["sessions"]
        assert session["listening"]
        sending = asyncio.ensure_future(services.engine.send(KEY, PROMPT))
        answer = await held
        assert answer.status_code == 200 and answer.text == wake.message([PROMPT])
        w.write(w.claude_file(SESSION), [woken(w.project, answer.text)])
        assert (await sending)["status"] == "started"

        # A file that can't be read is left alone, and Settings says why the hooks aren't there.
        (home / "settings.json").write_text("{not json")
        [tool] = (await client.get("/api/wake")).json()["tools"]
        assert not tool["installed"] and tool["error"]
        (home / "settings.json").write_text(json.dumps(config))

        # An agent no longer watched: exactly its hooks are removed, and one left in a session
        # is told to end.
        settings = {**(await client.get("/api/settings")).json(), "sources": ["codex"]}
        assert (await client.put("/api/settings", json=settings)).status_code == 200
        assert json.loads((home / "settings.json").read_text()) == USERS_OWN
        assert (await client.get("/api/wake")).json()["tools"] == []
        assert (await client.post("/api/hooks/claude/wait", json=STOPPED, headers=headers)).status_code == 410
        assert (await client.put("/api/wake", json={"tool": "claude", "enabled": True})).status_code == 405
