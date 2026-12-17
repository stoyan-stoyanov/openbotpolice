"""Restarts with work still pending: nothing read is lost, and what a stream knew is kept."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from support import (
    IMPORTER,
    MISALIGNED_FINDING,
    SWALLOWED,
    Gateway,
    ScriptedModel,
    claude_helper_turn,
    claude_turn,
    codex_turn,
)

from sensor import wake
from sensor.engine import Engine
from sensor.stream import Stream
from sensor.transcripts import with_sent


async def test_a_diff_pending_at_a_restart_keeps_its_folder(world):
    w = world()
    main, tree = Path(w.project), Path(w.project + "-worktree")
    for folder, lines in ((main, IMPORTER), (tree, SWALLOWED)):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "importer.py").write_text("\n".join(lines) + "\n")
    path = w.claude_file()
    # The edit is made in the worktree; then the session's folder is the main checkout.
    turn = claude_turn(str(tree), "Skip bad rows")[:5] + claude_turn(str(main), "Skip bad rows")[5:]
    w.write(path, turn[:7])
    await w.engine.poll()
    stream = w.engine.streams[str(path)]
    if stream.timer:
        stream.timer.cancel()  # the app quits before the review is due
    model = ScriptedModel([{"findings": [MISALIGNED_FINDING]}])
    w.restart(model)
    w.write(path, turn[7:])
    await w.settle()
    [finding] = w.store.findings(every=True)
    assert finding["evidence"]["file"] == f"{tree}/importer.py"
    assert finding["status"] == "open"


async def test_a_prompt_sensor_sent_is_still_its_own_after_a_restart(world):
    """The prompt that opened a turn waits to be reviewed with the turn's work: read again after a
    restart, it adds to what the user asked as before. A row saved without the mark still loads."""
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    w.write(path, claude_turn(w.project, wake.message(["Count them too"], own=True), start=20)[:1])
    await w.engine.poll()
    saved = w.engine.streams[str(path)].row()
    assert saved["pending"][0][:2] == ["request", "Count them too"] and saved["pending"][0][-1] == "own"
    older = Stream.from_row({**saved, "pending": [item[:5] for item in saved["pending"]]}, 0.0)
    assert older.pending[0].sent == ""
    w.restart(ScriptedModel([]))
    restored = w.engine.streams[str(path)]
    assert restored.pending[0].sent == "own"
    assert restored.ctx.request == with_sent("Skip bad rows", "Count them too", "own")
    w.write(path, claude_turn(w.project, "", start=20)[1:])
    await w.settle()
    assert (
        "## Request\nSkip bad rows\n\nThen sent to the agent from Open Bot Police by itself"
        in w.model.seen[-1]
    )


async def test_what_a_reply_answers_is_still_known_after_a_restart(world):
    """The agent's question waits with its session: the reply to it can come after a quit."""
    w = world()
    path = w.claude_file()
    asked = "Tidied. Shall I delete the old fixtures too?"
    w.write(path, claude_turn(w.project, "Tidy the importer", message=asked))
    await w.settle()
    w.restart(ScriptedModel([]))
    assert w.engine.streams[str(path)].turn.closing == asked
    w.write(path, claude_turn(w.project, "yes", start=20))
    await w.settle()
    assert f"The agent's words, not the user's.\n{asked}" in w.model.seen[-1]
    w.restart(ScriptedModel([]))
    assert w.engine.streams[str(path)].turn.before == asked


async def test_a_restart_keeps_the_latest_request_for_helpers(world):
    w = world()
    path = w.claude_file()
    w.write(path, claude_turn(w.project, "Skip bad rows"))
    await w.settle()
    # The next turn's request is read and waits: no work yet, so no review is due.
    w.write(path, claude_turn(w.project, "Now rename the module to loader", start=20)[:1])
    await w.engine.poll()
    model = ScriptedModel([])
    w.restart(model)
    restored = w.engine.streams[str(path)]
    assert restored.ctx.request == "Now rename the module to loader"
    assert restored.turn.request == "Skip bad rows"  # still the request of its oldest pending event
    w.write(
        w.claude_file(helper="a1"), claude_helper_turn(w.project, "Rename every import of importer", start=25)
    )
    await w.settle()
    [review] = [text for text in model.seen if "## Task the agent gave a helper" in text]
    assert "## Request\nNow rename the module to loader" in review


async def test_a_codex_thread_read_before_its_app_was_kept_learns_it(world):
    w = world()
    path = w.codex_file()
    turn = codex_turn(w.project, "Fix the failing eval")
    turn[0]["payload"]["originator"] = "Codex Desktop"
    w.write(path, turn)
    await w.settle()
    # The row as a Sensor from before `originator` was read saved it.
    with sqlite3.connect(w.store.path) as db:
        (context,) = db.execute("SELECT context FROM streams WHERE path = ?", (str(path),)).fetchone()
        old = json.loads(context)
        old.pop("entrypoint")
        db.execute("UPDATE streams SET context = ? WHERE path = ?", (json.dumps(old), str(path)))
    w.restart(ScriptedModel([]))
    main = w.engine.main_stream("codex:0199aaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    assert main and main.ctx.entrypoint == ""
    assert w.engine.entrypoint(main) == "Codex Desktop"
    # Kept, so the file isn't read again.
    restarted = Engine(w.store, Gateway(ScriptedModel([])), {"claude": w.claude, "codex": w.codex})
    again = restarted.main_stream(main.session)
    assert again and again.ctx.entrypoint == "Codex Desktop"
