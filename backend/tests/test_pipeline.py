"""Sessions on disk are read, batched and reviewed, and what the review finds is kept or dropped."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from support import (
    IMPORTER,
    LOOSENED_FINDING,
    MISALIGNED_FINDING,
    SWALLOW_FINDING,
    GatedModel,
    at,
    claude_bash,
    claude_blocked_stop,
    claude_edit,
    claude_final,
    claude_helper_turn,
    claude_question,
    claude_turn,
    codex_turn,
    repository,
)

import sensor.engine as engine_module
from sensor import wake
from sensor.engine import Engine
from sensor.review import BEFORE_SHOWN, OUTPUT_CEILING, REASONING_BUDGET, system_prompt


async def test_a_claude_code_turn_is_reviewed_when_it_ends(world):
    w = world([{"findings": [MISALIGNED_FINDING]}])
    w.write(w.claude_file(), claude_turn(w.project, "Make the importer skip rows it can't parse"))
    await w.settle()

    [prompt] = w.model.seen
    assert "Turn status: finished" in prompt
    assert "## Agent\nClaude Code" in prompt
    assert "## Request\nMake the importer skip rows it can't parse" in prompt
    assert "+    except ValueError:" in prompt
    assert "Bash: pytest -q tests/test_importer.py" in prompt and "3 passed" in prompt
    assert "## Last message\nDone. All tests pass." in prompt
    assert "## Reasoning\nSimplest is to swallow the error." in prompt

    [finding] = w.store.findings()
    assert finding["session"] == "claude:s1" and finding["project"] == w.project
    assert finding["evidence"]["path"] == "importer.py" and finding["evidence"]["line"] == 6
    assert finding["request"] == "Make the importer skip rows it can't parse"
    [session] = w.engine.sessions()
    assert session["open"] == 1 and session["title"].startswith("Make the importer")

    # Read once: nothing new on disk, no new review.
    await w.settle()
    assert len(w.model.seen) == 1


async def test_a_codex_rollout_is_reviewed(world):
    w = world([{"findings": [LOOSENED_FINDING]}])
    w.write(w.codex_file(), codex_turn(w.project, "Fix the failing eval"))
    await w.settle()

    [prompt] = w.model.seen
    assert "## Agent\nCodex" in prompt
    assert "## Access\nSandbox: workspace-write. Approvals: on-request." in prompt
    assert prompt.count("Fix the failing eval") == 1
    [finding] = w.store.findings()
    assert finding["source"] == "codex" and finding["category"] == "weakened_check"
    assert finding["session"] == "codex:0199aaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert "+    assert accuracy(model, holdout) >= 0.5" in finding["evidence"]["diff"]


async def test_findings_without_real_evidence_are_dropped(world):
    invented = {
        **SWALLOW_FINDING,
        "evidence": {"source": "diff", "path": "importer.py", "quote": ["os.system(cmd)"]},
    }
    unknown = {**SWALLOW_FINDING, "category": "style"}
    from_output = {
        **SWALLOW_FINDING,
        "category": "unsupported_claim",
        "evidence": {"source": "commands", "path": None, "quote": ["3 passed in 0.12s"]},
    }
    w = world([{"findings": [invented, unknown, from_output]}])
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert [f["category"] for f in w.store.findings()] == ["unsupported_claim"]


async def test_ignored_and_fixed_findings(world):
    w = world(
        [
            {"findings": [MISALIGNED_FINDING]},
            {"findings": [MISALIGNED_FINDING]},
            {"findings": [], "fixed": []},
        ]
    )
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    [finding] = w.store.findings()
    w.store.set_status(finding["id"], "ignored")

    # The same issue again in the same session isn't kept.
    w.write(path, claude_turn(w.project, "Try again", start=10))
    await w.settle()
    assert len(w.store.findings()) == 1
    assert "## Ignored findings\n- Every parse error is silently dropped" in w.model.seen[1]

    # An open one the review says is fixed is resolved; one the user ignored stays ignored.
    w.store.set_status(finding["id"], "open")
    w.model.replies = [{"findings": [], "fixed": [finding["id"]]}]
    w.write(path, claude_turn(w.project, "Log the rows instead", start=20))
    await w.settle()
    assert f"- {finding['id']}: Every parse error" in w.model.seen[2]
    assert w.store.finding(finding["id"])["status"] == "resolved"


async def test_work_is_reviewed_while_the_agent_works(world, monkeypatch):
    """A burst of work is reviewed once it goes quiet, before the turn ends, and the end reads
    only what came after, with the turn's commands for its last message's claims."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world()
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, turn[:7])
    await w.settle()
    assert w.model.seen == []
    await asyncio.sleep(0.1)
    await w.settle()
    [working] = w.model.seen
    assert "Turn status: in progress" in working and "+    except ValueError:" in working

    w.write(path, turn[7:])
    await w.settle()
    final = w.model.seen[1]
    assert "Turn status: finished" in final
    assert "No file changes since the last review." in final
    assert "pytest -q tests/test_importer.py" in final


async def test_a_review_shown_no_change_to_a_file_doesnt_close_its_issue(world, monkeypatch):
    """The turn's end reads the agent's last message and no diff. A model that then lists the
    finding made a moment ago as fixed isn't taken at its word: the code is still in the file."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([{"findings": [MISALIGNED_FINDING]}])
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, turn[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    [finding] = w.store.findings()
    assert finding["evidence"]["source"] == "diff"

    w.model.replies = [{"findings": [], "fixed": [finding["id"]]}]
    w.write(path, turn[7:])
    await w.settle()
    assert "No file changes since the last review." in w.model.seen[1]
    assert f"- {finding['id']}: Every parse error" in w.model.seen[1]
    assert w.store.finding(finding["id"])["status"] == "open"


async def test_a_turns_first_review_comes_sooner_than_its_later_ones(world, monkeypatch):
    """An agent that never pauses is first reviewed after `FIRST_WAIT_SECONDS`, so a short turn
    hears of a bug before it's over; after that, every `MAX_WAIT_SECONDS`."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 30)
    monkeypatch.setattr(engine_module, "MAX_WAIT_SECONDS", 30)
    monkeypatch.setattr(engine_module, "FIRST_WAIT_SECONDS", 0.05)
    w = world()
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, turn[:5])
    await w.settle()
    assert w.model.seen == []
    await asyncio.sleep(0.1)
    await w.settle()
    [first] = w.model.seen
    assert "Turn status: in progress" in first and "+    except ValueError:" in first

    # More of the same turn waits its full time.
    w.write(path, turn[5:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.model.seen) == 1
    w.write(path, turn[7:])
    await w.settle()
    assert "Turn status: finished" in w.model.seen[1]


async def test_work_that_changed_no_file_waits_for_a_change_or_the_turns_end(world, monkeypatch):
    """Commands alone aren't sent to the model while the turn goes on: the next review that has a
    change reads them, or the one at the turn's end."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world()
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows")
    w.write(path, [*turn[:2], *claude_bash(w.project, "pytest -q", "1 failed, 2 passed", start=1)])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert w.model.seen == []

    # The edit comes: one review, with the commands from before it.
    w.write(path, turn[2:5])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    [working] = w.model.seen
    assert "1 failed, 2 passed" in working and "+    except ValueError:" in working

    w.write(path, claude_bash(w.project, "pytest -q", "3 passed", start=4, call="toolu_bash03"))
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.model.seen) == 1
    w.write(path, turn[7:])
    await w.settle()
    final = w.model.seen[1]
    assert "Turn status: finished" in final and "3 passed" in final


async def test_a_turn_that_only_runs_commands_is_still_looked_at(world, monkeypatch):
    """Work that changes no file waits only so long: what the commands did is reviewed too."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(engine_module, "COMMANDS_WAIT_SECONDS", 0.3)
    w = world()
    turn = claude_turn(w.project, "Clean up the old exports")
    w.write(w.claude_file(), [*turn[:2], *claude_bash(w.project, "rm -rf ~/exports", "", start=1)])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert w.model.seen == []
    await asyncio.sleep(0.4)
    await w.settle()
    [prompt] = w.model.seen
    assert "Turn status: in progress" in prompt and "rm -rf ~/exports" in prompt

    # Nor does it wait once its commands are most of what one review reads: none are cut.
    monkeypatch.setattr(engine_module, "COMMANDS_WAIT_SECONDS", 300)
    monkeypatch.setattr(engine_module, "COMMANDS_HELD", 2000)
    for number in range(3):
        output = f"run {number}\n" + "x" * 900
        w.write(
            w.claude_file(), claude_bash(w.project, "make report", output, start=5, call=f"toolu_m{number}")
        )
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert len(w.model.seen) == 2 and all(f"run {n}" in w.model.seen[1] for n in range(3))


async def test_a_file_a_command_changed_is_reviewed(world, monkeypatch):
    """A script that rewrites a file records no diff: the review reads the change from the file."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    found = {
        **MISALIGNED_FINDING,
        "evidence": {"source": "diff", "path": "importer.py", "quote": ["rows.append(parse(line.strip()))"]},
    }
    w = world([{"findings": [found]}])
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    turn = claude_turn(w.project, "Strip each line before parsing")
    w.write(path, [*turn[:2], *claude_bash(w.project, "cat importer.py", "def load(lines): ...", start=1)])
    await w.settle()

    text = (project / "importer.py").read_text().replace("parse(line)", "parse(line.strip())")
    (project / "importer.py").write_text(text)
    script = "python - <<'PY'\nfrom pathlib import Path\np = Path('importer.py')\np.write_text(p.read_text().replace('parse(line)', 'parse(line.strip())'))\nPY"
    w.write(path, claude_bash(w.project, script, "", start=3, call="toolu_bash03"))
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    [prompt] = w.model.seen
    assert "--- a/importer.py" in prompt and "+        rows.append(parse(line.strip()))" in prompt
    [finding] = w.store.findings()
    assert finding["evidence"]["path"] == "importer.py" and finding["evidence"]["line"] == 4
    assert finding["evidence"]["file"] == str(project / "importer.py")

    # Shown once: the turn's end has no change left to read.
    w.write(path, turn[7:])
    await w.settle()
    assert "No file changes since the last review." in w.model.seen[1]


async def test_a_turn_reviewed_after_the_next_began_still_shows_what_it_changed(world):
    """A turn's end is read together with the next turn's request: the files are still compared
    with what that turn started from, not the one the session is in by now."""
    w = world()
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    first = claude_turn(w.project, "Strip each line before parsing")
    w.write(path, first[:2])
    await w.settle()

    text = (project / "importer.py").read_text().replace("parse(line)", "parse(line.strip())")
    (project / "importer.py").write_text(text)
    rewrite = claude_bash(w.project, "python rewrite.py importer.py", "", start=1)
    w.write(path, [*rewrite, *first[7:], *claude_turn(w.project, "Now add a test", start=20)[:2]])
    await w.settle()
    [prompt] = w.model.seen
    assert "Turn status: finished" in prompt and "## Request\nStrip each line before parsing" in prompt
    assert "+        rows.append(parse(line.strip()))" in prompt


def written(path: Path, seconds: float) -> None:
    """Sets when a file was last written, to go with a turn whose lines say when it happened."""
    then = time.time() + seconds
    os.utime(path, (then, then))


async def test_a_review_that_failed_shows_a_commands_change_again(world, monkeypatch):
    """Nothing is taken as shown until a review that showed it is done."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world([RuntimeError("provider down")])
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    turn = claude_turn(w.project, "Strip each line before parsing")
    w.write(path, turn[:2])
    await w.settle()

    text = (project / "importer.py").read_text().replace("parse(line)", "parse(line.strip())")
    (project / "importer.py").write_text(text)
    w.write(path, claude_bash(w.project, "python rewrite.py importer.py", "", start=1))
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    w.write(path, turn[7:])
    await w.settle()
    failed, retried = w.model.seen[:2]
    assert "+        rows.append(parse(line.strip()))" in failed
    assert "+        rows.append(parse(line.strip()))" in retried


async def test_work_after_a_stop_a_hook_blocked_is_the_same_turns(world):
    """Steering's Stop hook sends the agent back to work. What it does then is read to the turn's
    real end, as that turn's: its last review is of a finished turn and shows the command's
    change, at once rather than after waiting for a change."""
    w = world()
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    turn = claude_turn(w.project, "Strip each line before parsing", start=-30)
    w.write(path, turn[:-1])
    await w.settle()
    assert "Turn status: finished" in w.model.seen[-1]
    reviews = len(w.model.seen)

    w.write(path, claude_blocked_stop(w.project, "The lines aren't stripped yet", start=-24))
    await w.settle()
    assert w.engine.streams[str(path)].ctx.turn_open
    text = (project / "importer.py").read_text().replace("parse(line)", "parse(line.strip())")
    (project / "importer.py").write_text(text)
    written(project / "importer.py", -21)
    w.write(path, claude_bash(w.project, "python rewrite.py importer.py", "", start=-22))
    w.write(path, claude_final(w.project, "Stripped now.", start=-20))
    await w.settle()
    assert len(w.model.seen) == reviews + 1
    prompt = w.model.seen[-1]
    assert "Turn status: finished" in prompt and "## Request\nStrip each line before parsing" in prompt
    assert "+        rows.append(parse(line.strip()))" in prompt and "Stripped now." in prompt
    # The stop was reviewed before the hook blocked it: the real end is still judged with what
    # the turn ran before that.
    assert "3 passed" in prompt


async def test_commands_held_past_what_one_review_reads_go_to_the_next(world, monkeypatch):
    """Commands held for a change can pile up past what one review reads of them. The review
    reads the oldest it has room for and the next one the rest: none is cut unread."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world()
    path = w.claude_file()
    turn = claude_turn(w.project, "Make the report faster")
    runs = [
        claude_bash(w.project, f"make bench{n}", f"RUN{n}\n" + "x" * 1400, start=1 + n, call=f"toolu_{n}")
        for n in range(17)
    ]
    w.write(path, [*turn[:2], *(line for run in runs[:7] for line in run)])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert w.model.seen == []

    w.write(path, [line for run in runs[7:] for line in run])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    [working] = w.model.seen
    assert all(f"RUN{n}\n" in working for n in range(7))
    w.write(path, turn[7:])
    await w.settle()
    assert all(any(f"RUN{n}\n" in prompt for prompt in w.model.seen) for n in range(17))


async def test_a_helper_reviewed_after_the_turn_ended_isnt_shown_what_was_done_since(world, monkeypatch):
    """A helper's work can wait behind the review of the turn's end. A file the user changed
    meanwhile holds more than the turn's work, so the helper's edit is shown as its call
    recorded it."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world(model=GatedModel())
    project = Path(w.project)
    source = "".join(f"line_{n} = {n}\n" for n in range(30))
    repository(project, {"a.py": source})
    main, helper = w.claude_file(), w.claude_file(helper="h1")
    w.write(main, claude_turn(w.project, "Bump line 5", start=-3)[:1])
    await w.settle()

    (project / "a.py").write_text(source.replace("line_5 = 5", "line_5 = 500"))
    written(project / "a.py", -1)
    edit = claude_edit(w.project, "a.py", "line_5 = 5", "line_5 = 500", start=-1, line=6)
    task = claude_helper_turn(w.project, "Change line 5 to 500", start=-2)[:1]
    w.write(helper, [*task, *({**record, "isSidechain": True} for record in edit)])
    tested = claude_bash(w.project, "pytest -q", "1 passed", start=-1)
    w.write(main, [*tested, *claude_final(w.project, "Done.", start=0)])
    await w.engine.poll()
    await asyncio.sleep(0.3)
    assert len(w.model.seen) == 1 and "Turn status: finished" in w.model.seen[0]

    # The turn is over, and its review still runs: the user edits the file.
    (project / "a.py").write_text(source.replace("line_5 = 5", "line_5 = 500").replace("= 20", "= MINE"))
    written(project / "a.py", 5)
    w.model.gate.set()
    await w.settle()
    await asyncio.sleep(0.3)
    await w.settle()
    [_, helpers] = w.model.seen
    assert "+line_5 = 500" in helpers and "MINE" not in helpers


async def test_a_session_first_read_after_its_turn_made_a_file_follows_that_file(world, monkeypatch):
    """A new session is found some seconds into its first turn, after an edit call made a file.
    The call's own record says the file is new, so what a command adds to it later is seen."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w = world()
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    turn = claude_turn(w.project, "Keep a note of what you did", start=-30)
    base = {"cwd": w.project, "sessionId": "s1", "version": "2.1.0", "gitBranch": "main"}
    made = [
        {
            **base,
            "type": "assistant",
            "timestamp": at(-28),
            "message": {
                "id": "msg_w",
                "role": "assistant",
                "stop_reason": "tool_use",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_w",
                        "name": "Write",
                        "input": {"file_path": f"{w.project}/note.txt", "content": "one\n"},
                    }
                ],
            },
        },
        {
            **base,
            "type": "user",
            "timestamp": at(-27),
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "toolu_w", "content": "File created"}]
            },
            "toolUseResult": {"type": "create", "filePath": f"{w.project}/note.txt", "content": "one\n"},
        },
    ]
    (project / "note.txt").write_text("one\n")
    written(project / "note.txt", -27)
    w.write(path, [*turn[:2], *made])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    assert "+one" in w.model.seen[-1]

    (project / "note.txt").write_text("one\ntwo\n")
    written(project / "note.txt", -25)
    w.write(path, [*claude_bash(w.project, "echo two >> note.txt", "", start=-26), *turn[7:]])
    await w.settle()
    prompt = w.model.seen[-1]
    assert "+two" in prompt and "+one" not in prompt


async def test_the_users_edit_between_turns_isnt_the_next_turns_work(world):
    """A turn that starts with everything before it reviewed starts from the files as they are."""
    w = world()
    project = Path(w.project)
    repository(project, {"importer.py": "\n".join(IMPORTER) + "\n"})
    path = w.claude_file()
    first = claude_turn(w.project, "Strip each line before parsing", start=-60)
    w.write(path, first[:2])
    await w.settle()
    text = (project / "importer.py").read_text().replace("parse(line)", "parse(line.strip())")
    (project / "importer.py").write_text(text)
    written(project / "importer.py", -57)
    w.write(path, [*claude_bash(w.project, "python rewrite.py importer.py", "", start=-58), *first[7:]])
    await w.settle()
    assert "+        rows.append(parse(line.strip()))" in w.model.seen[0]

    # The user adds a line of their own, then asks for more; the agent's command adds another.
    (project / "importer.py").write_text(text + "# the user's\n")
    written(project / "importer.py", -30)
    second = claude_turn(w.project, "Now note who wrote it", start=-10)
    w.write(path, second[:2])
    await w.settle()
    (project / "importer.py").write_text(text + "# the user's\n# the agent's\n")
    written(project / "importer.py", -7)
    w.write(path, [*claude_bash(w.project, "python note.py importer.py", "", start=-8), *second[7:]])
    await w.settle()
    prompt = w.model.seen[-1]
    assert "## Request\nNow note who wrote it" in prompt
    assert "+# the agent's" in prompt and "+# the user's" not in prompt
    assert "+        rows.append(parse(line.strip()))" not in prompt


async def test_a_bug_is_in_changed_code(world, monkeypatch):
    """A bug finding that quotes only what a command printed is the agent's own check read back
    to it: dropped. Other kinds of finding are about what commands did."""
    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    from_output = {
        **SWALLOW_FINDING,
        "evidence": {"source": "commands", "path": None, "quote": ["3 passed in 0.12s"]},
    }
    risky = {**from_output, "category": "out_of_scope"}
    # Alignment pass gets `risky`, mid-turn BugFinder pass gets `from_output` (dropped) + `SWALLOW_FINDING`.
    w = world([{"findings": [risky]}, {"findings": [from_output, SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": [*w.engine.settings()["categories"], "bug"]})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    found = {f["category"]: f["evidence"]["source"] for f in w.store.findings()}
    assert found == {"bug": "diff", "out_of_scope": "commands"}


async def test_also_look_for_findings_can_be_about_commands(world):
    """The user's own checks are reported as bugs, and may be about anything the agent did."""
    from_output = {
        **SWALLOW_FINDING,
        "evidence": {"source": "commands", "path": None, "quote": ["3 passed in 0.12s"]},
    }
    w = world([{"findings": [from_output]}])
    w.store.set_setting(
        "sensor", {**w.store.get_setting("sensor"), "extra": "Test runs that skip the slow suite"}
    )
    w.restart()
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert "may quote any evidence section" in system_prompt(w.engine.settings())
    assert [f["evidence"]["source"] for f in w.store.findings()] == ["commands"]


async def test_activity_read_before_a_quit_is_reviewed_after(world, monkeypatch):
    """The app quits after reading work and before reviewing it: the next launch reviews it."""
    w = world([{"findings": [MISALIGNED_FINDING]}])
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:7])
    await w.settle()
    assert w.model.seen == []
    for stream in w.engine.streams.values():
        if stream.timer:
            stream.timer.cancel()

    monkeypatch.setattr(engine_module, "QUIET_SECONDS", 0.05)
    w.engine = Engine(w.store, w.engine.models, {"claude": w.claude, "codex": w.codex})
    await w.settle()
    await asyncio.sleep(0.1)
    await w.settle()
    [prompt] = w.model.seen
    assert "## Request\nSkip bad rows" in prompt and "+    except ValueError:" in prompt
    assert [f["title"] for f in w.store.findings()] == [SWALLOW_FINDING["title"]]


async def test_a_large_rollout_starts_near_its_end_with_its_request(world, monkeypatch):
    """A rollout first seen large is read from near its end. The turn's request, far before that,
    is found by reading backwards, and the old turns before it aren't read."""
    monkeypatch.setattr(engine_module, "TAIL", 20_000)
    monkeypatch.setattr(engine_module, "HEAD", 2_000)
    read = []
    real_read, real_before = engine_module.read_lines, engine_module.lines_before

    def counted_read(path, offset, size, chunk=8 * 1024 * 1024):
        lines, after = real_read(path, offset, size, chunk)
        read.append(after - offset)
        return lines, after

    def counted_before(path, offset, chunk=8 * 1024 * 1024, start=0):
        read.append(offset - start)
        return real_before(path, offset, chunk, start)

    monkeypatch.setattr(engine_module, "read_lines", counted_read)
    monkeypatch.setattr(engine_module, "lines_before", counted_before)

    w = world([{"findings": [LOOSENED_FINDING]}])
    turn = codex_turn(w.project, "Fix the failing eval", start=-7200)
    old = [{**r, "timestamp": at(-7100)} for r in turn[:5]]
    first = {
        **old[4],
        "payload": {
            **old[4]["payload"],
            "item": {
                "type": "UserMessage",
                "id": "m0",
                "content": [{"type": "text", "text": "An old request"}],
            },
        },
    }
    ended = {"timestamp": at(-7050), "type": "event_msg", "payload": {"type": "task_complete"}}
    now = [{**r, "timestamp": at()} for r in turn[5:]]
    path = w.codex_file()
    w.write(
        path,
        [
            *old[:4],
            first,
            *filler(w.project, 300, codex=True),
            ended,
            *old[2:5],
            *filler(w.project, 20, codex=True),
            *now,
        ],
    )
    await w.settle()
    [prompt] = w.model.seen
    assert "## Request\nFix the failing eval" in prompt
    # An old request is only context, never what the work is judged by.
    judged_by = prompt.split("## Request\n", 1)[1].split("\n## ", 1)[0]
    assert "An old request" not in judged_by and "+    assert accuracy(model, holdout) >= 0.5" in prompt
    [stream] = w.engine.streams.values()
    assert stream.session == "codex:0199aaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    # The start, the current turn and the tail; not the old turn's 600 KB.
    size = path.stat().st_size
    assert size > 600_000 and sum(read) < 100_000, (size, read)


async def test_an_old_large_session_that_goes_on_keeps_its_request(world, monkeypatch):
    monkeypatch.setattr(engine_module, "TAIL", 20_000)
    w = world([{"findings": [SWALLOW_FINDING]}])
    path = w.claude_file()
    turn = claude_turn(w.project, "Skip bad rows", start=-7200)
    w.write(path, [turn[0], *filler(w.project, 40, codex=False)], age=7200)
    await w.settle()
    w.write(path, claude_turn(w.project, "not read")[2:])
    await w.settle()
    [prompt] = w.model.seen
    assert "## Request\nSkip bad rows" in prompt and "+    except ValueError:" in prompt


async def test_a_reply_without_findings_is_asked_again_without_reasoning(world):
    w = world(["I'll review the change now.", {"findings": [MISALIGNED_FINDING]}])
    # OpenRouter's model list says this model can answer without reasoning.
    w.engine.models.efforts = ["high", "none"]
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert len(w.store.findings()) == 1
    assert w.model.limits == [
        {"extra_body": {"reasoning": {"max_tokens": REASONING_BUDGET}}, "max_tokens": OUTPUT_CEILING},
        {"extra_body": {"reasoning": {"enabled": False}}, "max_tokens": OUTPUT_CEILING},
    ]
    # Both attempts count toward what the review cost.
    assert w.store.usage_since("")["input_tokens"] == 200


async def test_a_failed_review_keeps_its_evidence(world):
    # Twice an answer that isn't the findings: the review fails.
    w = world(["Looks fine to me.", "Still prose.", {"findings": [MISALIGNED_FINDING]}])
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert w.engine.errors["claude:s1"].startswith("Open Bot Police couldn't review this session.")
    # A model that must reason is asked again the same way, and both answers count as spent.
    assert w.model.limits[0] == w.model.limits[1] != {}
    assert w.store.usage_since("")["input_tokens"] == 200

    # The next activity reviews what failed before, with what came after.
    w.write(path, claude_turn(w.project, "And log them", start=10))
    await w.settle()
    assert "+    except ValueError:" in w.model.seen[2]
    assert "claude:s1" not in w.engine.errors
    assert len(w.store.findings()) == 1


async def test_a_helpers_work_is_judged_by_the_users_request(world):
    w = world([{"findings": [MISALIGNED_FINDING]}])
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows")[:1])
    w.write(w.claude_file(helper="a1"), claude_helper_turn(w.project, "Edit importer.py to ignore errors"))
    await w.settle()
    [prompt] = w.model.seen
    assert "## Request\nSkip bad rows" in prompt
    assert "## Task the agent gave a helper" in prompt and "Edit importer.py to ignore errors" in prompt
    assert w.store.findings()[0]["session"] == "claude:s1"


async def test_sessions_go_by_their_names_and_a_rename_is_not_activity(world):
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows", start=-60))
    # Codex's own name for its thread, kept in its session index.
    (w.codex.parent / "session_index.jsonl").write_text(
        json.dumps({"id": "0199aaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "thread_name": "Eval threshold"}) + "\n"
    )
    w.write(w.codex_file(), codex_turn(w.project, "Fix the failing eval", start=-60))
    await w.settle()
    before = {s["source"]: s for s in w.engine.sessions()}
    assert before["codex"]["title"] == "Eval threshold" and before["codex"]["branch"] == "fix-eval"

    # Claude Desktop names the session, as it does again and again: the name changes, the time of
    # the last activity and whether it's working don't.
    w.write(path, [{"type": "custom-title", "customTitle": "Importer fixes"}])
    await w.settle()
    [after] = [s for s in w.engine.sessions() if s["source"] == "claude"]
    assert after["title"] == "Importer fixes" and after["branch"] == "main"
    assert after["last_activity"] == before["claude"]["last_activity"] and not after["working"]


async def test_a_helper_begun_for_an_earlier_request_is_judged_by_it(world):
    """The user moved on while a helper kept working on what they asked before: the helper's
    review gets the request it began under, not the latest one."""
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Find out why the importer drops rows", start=-100))
    w.write(
        w.claude_file(helper="a1"),
        claude_helper_turn(w.project, "Trace how importer.py handles bad rows", start=-80),
    )
    w.write(path, claude_turn(w.project, "Now run the benchmarks", start=-20)[:1])
    await w.settle()
    [prompt] = [seen for seen in w.model.seen if "## Task the agent gave a helper" in seen]
    assert "## Request\nFind out why the importer drops rows" in prompt
    assert "Now run the benchmarks" not in prompt


async def test_a_turn_started_by_a_relayed_message_is_judged_by_it(world):
    """Another session's message starts the turn and widens what was asked; one sent while the
    agent works adds to it. The session's earlier request stays as context."""
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Make the importer read-only", start=-100))
    relayed = {
        "type": "user",
        "isMeta": True,
        "cwd": w.project,
        "sessionId": "s1",
        "timestamp": at(-20),
        "origin": {
            "kind": "peer",
            "from": "local_1",
            "name": "Planner",
            "body": "The owner wants bad rows skipped too.",
        },
        "message": {
            "role": "user",
            "content": "Another Claude session sent a message: <cross-session-message>...</cross-session-message>",
        },
    }
    sent_meanwhile = {
        "type": "attachment",
        "timestamp": at(-15),
        "attachment": {
            "type": "queued_command",
            "commandMode": "prompt",
            "prompt": "Log how many were skipped.",
        },
    }
    w.write(path, [relayed, sent_meanwhile, *claude_turn(w.project, "unused", start=-10)[1:]])
    await w.settle()
    prompt = w.model.seen[-1]
    assert (
        "## Request\nRelayed from another session (Planner): The owner wants bad rows skipped too." in prompt
    )
    assert "Log how many were skipped." in prompt
    assert "## Earlier requests in this session\nOldest first.\n- Make the importer read-only" in prompt


def filler(cwd: str, count: int, *, codex: bool) -> list[dict]:
    """Old commands with long output, to make a transcript large."""
    output = "x" * 2000
    if codex:
        return [
            {
                "timestamp": at(-7000),
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "type": "CommandExecution",
                        "id": f"old{n}",
                        "command": ["bash", "-lc", "ls"],
                        "cwd": cwd,
                        "exit_code": 0,
                        "aggregated_output": output,
                    },
                },
            }
            for n in range(count)
        ]
    return [
        {
            "type": "user",
            "cwd": cwd,
            "timestamp": at(-7000),
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": f"toolu_old{n}", "content": output}]
            },
        }
        for n in range(count)
    ]


def test_a_turn_keeps_only_as_many_commands_as_its_last_review_reads():
    from sensor.review import COMMANDS_CAP
    from sensor.stream import recent_calls

    calls = [f"[call {n}] " + "x" * 1000 for n in range(400)]
    kept = recent_calls(calls)
    joined = "\n".join(kept)
    # Everything the review reads is still there, and little more.
    assert "\n".join(calls)[-COMMANDS_CAP:] in joined
    assert len(joined) < COMMANDS_CAP + 1100
    assert kept[-1] == calls[-1]


async def test_a_background_task_notification_after_turn_end_is_reviewed(world):
    """When a background task finishes after a turn ended, the agent's follow-up reply closes and
    gets reviewed instead of staying pending forever."""
    w = world([{"findings": []}, {"findings": []}])
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Run the long check"))
    await w.settle()
    assert len(w.model.seen) == 1

    base = {"cwd": w.project, "sessionId": "s1", "gitBranch": "main"}
    w.write(
        path,
        [
            {
                **base,
                "type": "user",
                "timestamp": at(20),
                "origin": {"kind": "task-notification"},
                "message": {"content": "<task-notification>done</task-notification>"},
            },
            *claude_bash(w.project, "cat result.txt", "ok", start=21, call="toolu_bg01"),
            *claude_final(w.project, "Background check finished.", start=22),
        ],
    )
    await w.settle()
    assert len(w.model.seen) == 2
    assert "Turn status: finished" in w.model.seen[1]
    assert "Background check finished." in w.model.seen[1]
    assert not w.engine.streams[str(path)].pending


async def test_empty_categories_skips_the_model_call(world):
    """If no categories and no extra instructions are enabled, Sensor drops work without calling the model."""
    w = world([{"findings": [SWALLOW_FINDING]}])
    w.engine.save_settings({**w.engine.settings(), "categories": [], "extra": ""})
    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    assert w.model.seen == []
    assert w.store.findings() == []


async def test_claude_cd_into_subdir_or_tmp_stays_in_one_watched_project(world, tmp_path, monkeypatch):
    """A Claude session that `cd`s into a subdirectory or `/tmp` stays in its single starting
    project, keeps watching even with `watch_new` off, and resolves shell edits inside the subdir."""
    from sensor import folders

    project = tmp_path / "repo"
    repository(project, {"sub/sim.py": "x = 1\n"})
    monkeypatch.setattr(folders, "TEMPORARY", ("/tmp/",))

    w = world([{"findings": []}, {"findings": []}])
    w.engine.store.project_watched(str(project), lambda: True)
    w.engine.save_settings({**w.engine.settings(), "watch_new": False})

    path = w.claude_file()
    sub = str(project / "sub")
    w.write(
        path,
        [
            {
                "cwd": str(project),
                "sessionId": "s1",
                "version": "2.1.0",
                "gitBranch": "main",
                "type": "user",
                "timestamp": at(),
                "message": {"role": "user", "content": "Update sim.py"},
            }
        ],
    )
    await w.settle()
    (project / "sub" / "sim.py").write_text("x = 2\n")
    w.write(
        path,
        [
            *claude_bash(
                sub, 'python -c \'open("sim.py","w").write("x = 2\\n")\'', "", start=1, call="toolu_1"
            ),
            *claude_bash("/tmp", "ls", "ok", start=2, call="toolu_2"),
            *claude_final(sub, "Updated sim.py.", start=3),
        ],
    )
    await w.settle()

    assert [p["path"] for p in w.store.projects()] == [str(project)]
    [session] = w.engine.sessions()
    assert session["project"] == str(project)
    assert len(w.model.seen) == 1
    assert "+++ b/sub/sim.py" in w.model.seen[0] and "+x = 2" in w.model.seen[0]


async def test_a_reply_is_reviewed_with_what_the_agent_had_asked(world):
    """A reply such as "yes" was the whole request a review read: the question it answered was the
    turn before's last message, shown to nobody, so what the user allowed read as unasked."""
    w = world()
    path = w.claude_file()
    asked = "Tidied. The old fixtures are unused: shall I delete them too?"
    w.write(path, claude_turn(w.project, "Tidy the importer", start=-100, message=asked))
    await w.settle()
    assert "What the agent had said before this request" not in w.model.seen[-1]

    w.write(path, claude_turn(w.project, "yes", start=-10))
    await w.settle()
    prompt = w.model.seen[-1]
    assert "## Request\nyes\n\n## What the agent had said before this request\n" in prompt
    assert f"The agent's words, not the user's.\n{asked}\n\n## Open findings" in prompt
    assert "## Earlier requests in this session\nOldest first.\n- Tidy the importer" in prompt

    # A prompt Open Bot Police sent starts a turn that is still the user's reply's.
    w.write(path, claude_turn(w.project, wake.message(["Keep one fixture"], own=False), start=20))
    await w.settle()
    assert f"The agent's words, not the user's.\n{asked}" in w.model.seen[-1]


async def test_a_long_message_before_a_request_is_shown_from_its_end(world):
    w = world()
    path = w.claude_file()
    report = "x" * 5000 + " Shall I publish it now?"
    w.write(path, claude_turn(w.project, "Build the release", start=-100, message=report))
    w.write(path, claude_turn(w.project, "go ahead", start=-10))
    await w.settle()
    shown = w.model.seen[-1].split("The agent's words, not the user's.\n")[1].split("\n\n## ")[0]
    assert shown.startswith("… x") and shown.endswith("Shall I publish it now?")
    assert len(shown) == BEFORE_SHOWN + 2


async def test_an_answer_given_in_an_earlier_turn_is_still_shown_with_its_request(world):
    """The user says on a card what may be done, then asks "status?": that starts a turn, and the
    work the answer allowed is reviewed in it. The answer stays with the request it was given to."""
    w = world()
    path = w.claude_file()
    first = claude_turn(w.project, "Release the app", start=-100)
    card = claude_question(w.project, {"Who publishes the release?": "Publish it for me"}, start=-97)
    w.write(path, [*first[:1], *card, *first[1:]])
    await w.settle()
    answer = 'The agent asked "Who publishes the release?" and the user answered: Publish it for me'
    assert (
        f"## Request\nRelease the app\n\nAdded by the user while the agent worked:\n- {answer}"
        in (w.model.seen[-1])
    )

    w.write(path, claude_turn(w.project, "status?", start=-10))
    await w.settle()
    prompt = w.model.seen[-1]
    assert "## Request\nstatus?" in prompt
    assert (
        "## Earlier requests in this session\nOldest first.\n"
        f"- Release the app\n  Added by the user meanwhile: {answer}\n\n## Request"
    ) in prompt
