"""A review's diff comes from the files: what a command changed is seen, nothing is shown twice,
and nothing from before the turn is shown as the turn's."""

from __future__ import annotations

import os
import subprocess
import time

from support import repository

import sensor.tree as tree_module
from sensor.tree import MAX_FILE, Changes, Tree

BEFORE = "def load(lines):\n    return [parse(line) for line in lines]\n"
AFTER = "def load(lines):\n    return [parse(line) for line in lines if line]\n"


class Looked:
    """A tree of a turn that began a second ago in `folder`, looked at as the turn began."""

    def __init__(self, folder, began: float | None = None):
        self.folder, self.began, self.tree = str(folder), began or time.time() - 1, Tree()
        self.tree.turn(self.folder, self.began)

    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def changes(
        self,
        command: str = "",
        *,
        edited: dict[str, int] | None = None,
        budget: int = 60_000,
        ended: float = 0.0,
        texts: dict[str, str] | None = None,
    ) -> Changes:
        """What a review of a batch with that shell command and those edit calls would show."""
        edits = {self.path(name): (name, self.folder, size) for name, size in (edited or {}).items()}
        named = self.tree.named(command, self.folder)
        said = {self.path(name): text for name, text in (texts or {}).items()}
        return self.tree.changes(edits, named, budget, self.folder, self.began, ended, said)

    @property
    def start(self):
        return self.tree.starts[self.began]


def aged(path, seconds: float) -> None:
    old = time.time() - seconds
    os.utime(path, (old, old))


def test_a_file_a_command_rewrote_is_compared_with_what_the_turn_started_from(tmp_path):
    repository(tmp_path, {"src/importer.py": BEFORE})
    turn = Looked(tmp_path)
    (tmp_path / "src/importer.py").write_text(AFTER)

    changes = turn.changes("python - <<'PY'\nPath('src/importer.py').write_text(new)\nPY")
    [(path, diff)] = changes.diffs.items()
    assert path == "src/importer.py" and changes.roots[path] == str(tmp_path)
    assert "-    return [parse(line) for line in lines]" in diff
    assert "+    return [parse(line) for line in lines if line]" in diff


def test_a_review_that_failed_shows_the_change_again_and_one_that_ran_doesnt(tmp_path):
    repository(tmp_path, {"importer.py": BEFORE})
    turn = Looked(tmp_path)
    (tmp_path / "importer.py").write_text(AFTER)

    first = turn.changes("sed -i s/x/y/ importer.py")
    assert turn.changes("sed -i s/x/y/ importer.py").diffs == first.diffs != {}
    turn.tree.settle(first)
    assert turn.changes("sed -i s/x/y/ importer.py").diffs == {}

    # The next change runs from what was shown, not from the commit.
    (tmp_path / "importer.py").write_text(AFTER + "\n\ndef parse(line):\n    return line\n")
    [diff] = turn.changes("sed -i s/x/y/ importer.py").diffs.values()
    assert "+def parse(line):" in diff and "if line]" in diff and "-    return [parse" not in diff


def test_work_from_before_the_turn_isnt_shown_as_the_turns(tmp_path):
    """Files with uncommitted work, tracked or not, rewritten by a command nothing named them
    before: the checkout was looked at as the turn began, so each diff starts from what the file
    held then."""
    repository(tmp_path, {"importer.py": BEFORE, "notes.md": "old\n"})
    (tmp_path / "importer.py").write_text("# mine, not committed\n" + BEFORE)
    (tmp_path / "todo.txt").write_text("mine too, never added\n")
    (tmp_path / "staged.py").write_text("added = 'not committed'\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "staged.py"], check=True, capture_output=True)
    for name in ("importer.py", "todo.txt", "staged.py"):
        aged(tmp_path / name, 600)
    turn = Looked(tmp_path)

    (tmp_path / "importer.py").write_text("# mine, not committed\n" + AFTER)
    (tmp_path / "todo.txt").write_text("mine too, never added\nand the agent's line\n")
    (tmp_path / "staged.py").write_text("added = 'rewritten'\n")
    (tmp_path / "fresh.py").write_text("made = 'in this turn'\n")
    changes = turn.changes("python rewrite.py importer.py todo.txt staged.py fresh.py")
    assert sorted(changes.diffs) == ["fresh.py", "importer.py", "staged.py", "todo.txt"]
    assert "if line]" in changes.diffs["importer.py"] and "+# mine" not in changes.diffs["importer.py"]
    assert (
        "+and the agent's line" in changes.diffs["todo.txt"] and "+mine too" not in changes.diffs["todo.txt"]
    )
    assert "-added = 'not committed'" in changes.diffs["staged.py"]
    assert changes.diffs["fresh.py"].startswith("--- /dev/null")


def test_a_file_the_turn_changed_before_it_was_seen_cant_say(tmp_path):
    """Sensor reads a new session some seconds into its first turn. What a file held before the
    turn changed it can't be said then, even when it holds what the commit has again: the edit
    calls' own diffs stand, and nothing is taken as shown."""
    repository(tmp_path, {"importer.py": BEFORE, "other.py": "x = 1\n"})
    (tmp_path / "todo.txt").write_text("mine, never added\n")
    aged(tmp_path / "todo.txt", 600)
    began = time.time() - 20
    # The user's uncommitted work in a tracked file, which the turn put back as committed; an
    # untracked file it added to; one it made with a command. All before the turn was seen.
    (tmp_path / "importer.py").write_text(BEFORE)
    (tmp_path / "todo.txt").write_text("mine, never added\nand the agent's line\n")
    (tmp_path / "made.txt").write_text("one\n")
    turn = Looked(tmp_path, began)

    edited = {"importer.py": 30, "todo.txt": 30}
    changes = turn.changes("python gen.py importer.py todo.txt made.txt", edited=edited)
    assert changes.diffs == {} and changes.dropped == set() and changes.settled == {}
    turn.tree.settle(changes)
    assert turn.start.shown == {}


def test_a_file_an_edit_call_made_before_the_turn_was_seen_starts_from_nothing(tmp_path):
    """The edit call's own record says it made the file, so what a command does to it later in
    the turn is seen."""
    repository(tmp_path, {"importer.py": BEFORE})
    began = time.time() - 20
    (tmp_path / "note.txt").write_text("one\n")
    turn = Looked(tmp_path, began)
    turn.tree.made([turn.path("note.txt")])

    first = turn.changes(edited={"note.txt": 30})
    assert first.diffs["note.txt"].startswith("--- /dev/null") and "+one" in first.diffs["note.txt"]
    turn.tree.settle(first)
    (tmp_path / "note.txt").write_text("one\ntwo\n")
    [diff] = turn.changes("echo two >> note.txt").diffs.values()
    assert "+two" in diff and "+one" not in diff


def test_a_file_made_in_an_earlier_turn_isnt_new_in_the_next(tmp_path, monkeypatch):
    """A helper's lines can be read after the next turn began, in a checkout too big to look at
    whole: the file its edit call made was there when that turn started."""
    repository(tmp_path, {"importer.py": BEFORE})
    monkeypatch.setattr(tree_module, "MAX_TRACKED", 0)
    (tmp_path / "note.txt").write_text("the earlier turn's\n")
    aged(tmp_path / "note.txt", 60)
    turn = Looked(tmp_path, time.time() - 20)
    turn.tree.made([turn.path("note.txt")])
    (tmp_path / "note.txt").write_text("the earlier turn's\nand this turn's\n")
    changes = turn.changes("echo x >> note.txt", edited={"note.txt": 30})
    assert changes.diffs == {} and changes.dropped == set()


def test_an_untracked_file_named_before_the_turn_changes_it_has_a_start(tmp_path):
    repository(tmp_path, {"importer.py": BEFORE})
    (tmp_path / "todo.txt").write_text("mine, never added\n")
    aged(tmp_path / "todo.txt", 600)
    turn = Looked(tmp_path)
    turn.tree.note(turn.tree.named("cat todo.txt", str(tmp_path)))
    (tmp_path / "todo.txt").write_text("mine, never added\nand the agent's line\n")
    [diff] = turn.changes("python rewrite.py todo.txt").diffs.values()
    assert "+and the agent's line" in diff and "+mine" not in diff


def test_a_file_named_before_it_changes_starts_from_what_it_held(tmp_path, monkeypatch):
    """In a checkout too big to look at whole, a file a call names before the turn changes it is
    remembered then; one nothing named in time can't be said, and isn't shown."""
    repository(tmp_path, {"importer.py": BEFORE, "other.py": "x = 1\n"})
    monkeypatch.setattr(tree_module, "MAX_TRACKED", 1)
    turn = Looked(tmp_path)

    turn.tree.note(turn.tree.named("cat importer.py", str(tmp_path)))
    (tmp_path / "importer.py").write_text(AFTER)
    (tmp_path / "other.py").write_text("x = 2\n")
    changes = turn.changes("sed -i s/x/y/ importer.py other.py", edited={"other.py": 40})
    assert list(changes.diffs) == ["importer.py"]
    # The edit call's own diff of the other stands.
    assert changes.dropped == set()


def test_someone_elses_change_between_turns_isnt_the_next_turns(tmp_path):
    repository(tmp_path, {"importer.py": BEFORE})
    path = tmp_path / "importer.py"
    first = Looked(tmp_path, time.time() - 300)
    path.write_text(AFTER)
    aged(path, 250)
    first.tree.settle(first.changes("sed -i s/x/y/ importer.py"))

    # The user edits the file after the turn, then a new turn's command changes it again. The
    # first turn was reviewed, so the new one starts from the file as it is.
    path.write_text("# the user's\n" + AFTER)
    aged(path, 120)
    first.tree.turn(str(tmp_path), time.time() - 1, reviewed=True)
    path.write_text("# the user's\n" + AFTER + "# the agent's\n")
    named = [str(path)]
    [diff] = first.tree.changes({}, named, 60_000, str(tmp_path), first.tree.turn_at).diffs.values()
    assert "+# the agent's" in diff and "+# the user's" not in diff


def test_a_turn_reviewed_late_isnt_shown_what_was_done_after_it(tmp_path):
    """A turn's review runs after the turn ended and the next began. A file changed since then
    holds more than that turn's work: its edit calls' diffs stand, nothing is taken as shown, and
    the next turn's own review still shows what that turn did."""
    repository(tmp_path, {"f.py": BEFORE, "g.py": "g = 1\n", "h.py": "h = 1\n"})
    first = Looked(tmp_path, time.time() - 300)
    for name in ("f.py", "g.py", "h.py"):
        (tmp_path / name).write_text((tmp_path / name).read_text() + "# first turn\n")
        aged(tmp_path / name, 250)
    ended = time.time() - 200
    # The user edits one file after the turn; the next turn begins and edits another.
    (tmp_path / "g.py").write_text("g = 1\n# first turn\n# the user's\n")
    aged(tmp_path / "g.py", 150)
    second = time.time() - 100
    first.tree.turn(str(tmp_path), second)
    (tmp_path / "h.py").write_text("h = 1\n# first turn\n# second turn\n")
    aged(tmp_path / "h.py", 50)

    edited = {"f.py": 30, "g.py": 30, "h.py": 30}
    late = first.changes(edited=edited, ended=ended)
    assert list(late.diffs) == ["f.py"] and late.dropped == {"f.py"}
    # Without the turn's end, the next turn's start is as far as its work can reach.
    assert sorted(first.changes(edited=edited).diffs) == ["f.py", "g.py"]
    first.tree.settle(late)

    named = [str(tmp_path / "h.py"), str(tmp_path / "g.py")]
    [(path, diff)] = first.tree.changes({}, named, 60_000, str(tmp_path), second).diffs.items()
    assert path == "h.py" and "+# second turn" in diff and "+# first turn" not in diff


def test_a_turns_changes_are_still_its_own_once_the_next_turn_began(tmp_path):
    """A turn's end can be reviewed after the next turn started, and after the agent committed."""
    repository(tmp_path, {"importer.py": BEFORE})
    path = tmp_path / "importer.py"
    first = Looked(tmp_path, time.time() - 100)
    path.write_text(AFTER)
    aged(path, 50)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    commit = ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qam", "the turn's work"]
    subprocess.run(["git", "-C", str(tmp_path), *commit], check=True, capture_output=True, env=env)
    first.tree.turn(str(tmp_path), time.time() - 30)

    [diff] = first.changes("sed -i s/x/y/ importer.py").diffs.values()
    assert "+    return [parse(line) for line in lines if line]" in diff
    assert first.tree.turn_of(time.time() - 60) == first.began


def test_files_git_ignores_and_files_that_arent_text_are_never_shown(tmp_path):
    repository(tmp_path, {".gitignore": ".env\n*.log\n", "importer.py": BEFORE, "logo.png": "x"})
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "key.txt").write_text("secret\n")
    turn = Looked(tmp_path)
    (tmp_path / ".env").write_text("TOKEN=secret\n")
    (tmp_path / "run.log").write_text("started\n")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\0\0")
    (tmp_path / "importer.py").write_text("x" * (MAX_FILE + 1))
    (tmp_path / "notes.txt").write_text("kept\n")

    changes = turn.changes(
        "cat .env run.log logo.png importer.py notes.txt ../outside.txt .GIT/config .git/config"
    )
    assert list(changes.diffs) == ["notes.txt"]
    assert not any(".env" in path or "run.log" in path or "config" in path for path in changes.settled)


def test_a_path_git_wont_answer_for_doesnt_hide_the_others(tmp_path):
    """A file reached through a link is never read, and the files named with it still are."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "key.txt").write_text("secret\n")
    project = tmp_path / "project"
    repository(project, {"importer.py": BEFORE})
    (project / "link").symlink_to(elsewhere)
    turn = Looked(project)
    (project / "importer.py").write_text(AFTER)
    (elsewhere / "key.txt").write_text("another secret\n")

    changes = turn.changes("cat link/key.txt importer.py")
    assert list(changes.diffs) == ["importer.py"]
    assert not any("key.txt" in path for path in changes.settled)


def test_a_new_file_and_a_deleted_one(tmp_path):
    repository(tmp_path, {"importer.py": BEFORE, "old.py": "gone = True\n"})
    turn = Looked(tmp_path)
    (tmp_path / "new.py").write_text("made = True\n")
    (tmp_path / "old.py").unlink()
    # A file still there is named by the command; one it removed, by an edit call or an earlier look.
    turn.tree.note([turn.path("old.py")])
    changes = turn.changes("mv x new.py", edited={"old.py": 30})
    assert changes.diffs["new.py"].startswith("--- /dev/null\n+++ b/new.py")
    assert changes.diffs["old.py"].startswith("--- a/old.py\n+++ /dev/null")

    # A scratch file made and removed between reviews shows nothing, the edit call's diff neither.
    turn.tree.settle(changes)
    scratch = tmp_path / "scratch.py"
    scratch.write_text("print(1)\n")
    named = turn.tree.named("python scratch.py", str(tmp_path))
    scratch.unlink()
    gone = turn.tree.changes(
        {turn.path("scratch.py"): ("scratch.py", str(tmp_path), 20)}, named, 60_000, str(tmp_path), turn.began
    )
    assert gone.diffs == {} and gone.dropped == {"scratch.py"}


def test_a_file_a_command_has_only_begun_to_write_isnt_a_change_yet(tmp_path):
    """`> out.txt` makes the file empty while its command runs: nothing to read, so the batch
    isn't one that changed a file. What the command writes is shown once it's there."""
    repository(tmp_path, {"importer.py": BEFORE})
    turn = Looked(tmp_path)
    (tmp_path / "out.txt").write_text("")

    begun = turn.changes("python run.py > out.txt")
    assert begun.diffs == {}
    turn.tree.settle(begun)
    (tmp_path / "out.txt").write_text("3 rows read\n")
    [(path, diff)] = turn.changes("cat out.txt").diffs.items()
    assert path == "out.txt" and "+3 rows read" in diff


def test_an_edit_and_a_command_on_one_file_show_as_one_change(tmp_path):
    """The file's own diff stands in for the edit call's, so what a command did to the file after
    the edit is shown too, and nothing is taken as shown that wasn't."""
    repository(tmp_path, {"c.py": "y = 1\n"})
    turn = Looked(tmp_path)
    # The edit tool writes a new file, then `sed` changes it, in one batch.
    (tmp_path / "new.py").write_text("v = BAD\n")
    made = turn.changes("sed -i s/1/BAD/ new.py", edited={"new.py": 30})
    assert "+v = BAD" in made.diffs["new.py"] and made.dropped == {"new.py"}
    turn.tree.settle(made)

    # An edit call takes c.py to y = 2; a command whose call isn't read yet has made it y = 3.
    (tmp_path / "c.py").write_text("y = 3\n")
    raced = turn.changes(edited={"c.py": 30})
    assert "-y = 1" in raced.diffs["c.py"] and "+y = 3" in raced.diffs["c.py"]
    turn.tree.settle(raced)
    # The command's call arrives: the file is as the review showed it.
    assert turn.changes("sed -i s/2/3/ c.py").diffs == {}
    # The same edit read again: not shown twice.
    assert turn.changes(edited={"c.py": 30}).dropped == {"c.py"}


def test_changes_past_the_budget_wait_for_the_next_review(tmp_path):
    repository(tmp_path, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    turn = Looked(tmp_path)
    (tmp_path / "a.py").write_text("a = 2\n" * 50)
    (tmp_path / "b.py").write_text("b = 2\n" * 50)

    first = turn.changes("python gen.py a.py b.py", edited={"a.py": 30, "b.py": 30}, budget=400)
    # The edit call's diff of the file that waits isn't shown now and again later.
    assert list(first.diffs) == ["a.py"] and first.left == {turn.path("b.py"): turn.began}
    assert first.dropped == {"a.py", "b.py"}
    turn.tree.settle(first)
    # The next turn begins before the file that waits is reviewed: it is still its own turn's.
    later = time.time()
    turn.tree.turn(str(tmp_path), later)
    second = turn.tree.changes({}, [], 400, str(tmp_path), later)
    assert list(second.diffs) == ["b.py"] and second.left == {}
    assert "-b = 1" in second.diffs["b.py"]


def test_an_edit_whose_file_waited_for_room_is_shown_once_the_file_cant_say(tmp_path):
    """A file whose change didn't fit a review waits for the next, and its edit call's diff isn't
    shown meanwhile. When the next turn changed the file before that review, the file can't say
    what this turn did: the edit call's diff is shown then, and the file is let go."""
    repository(tmp_path, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    turn = Looked(tmp_path, time.time() - 10)
    (tmp_path / "a.py").write_text("a = 2\n" * 50)
    (tmp_path / "b.py").write_text("b = 2\n" * 50)
    edit = "--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-b = 1\n+b = 2\n"

    def first() -> Changes:
        said = {"b.py": edit}
        return turn.changes("python gen.py a.py", edited={"a.py": 30, "b.py": 30}, budget=400, texts=said)

    waits = first()
    assert list(waits.diffs) == ["a.py"] and "b.py" in waits.dropped
    assert waits.kept == {turn.path("b.py"): ("b.py", str(tmp_path), edit)}
    turn.tree.settle(waits)

    # The next turn begins and changes the file before a review has room for it.
    later = time.time() - 5
    turn.tree.turn(str(tmp_path), later)
    (tmp_path / "b.py").write_text("b = 3\n")
    second = turn.changes(budget=400)
    assert second.diffs == {"b.py": edit} and second.roots == {"b.py": str(tmp_path)}
    assert second.settled == {} and second.left == {}
    turn.tree.settle(second)
    assert turn.tree.waiting == {} and turn.tree.kept == {}
    assert turn.changes(budget=400).diffs == {}


def test_an_edit_whose_file_waited_for_room_isnt_shown_beside_the_files_own_diff(tmp_path):
    repository(tmp_path, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    turn = Looked(tmp_path)
    (tmp_path / "a.py").write_text("a = 2\n" * 50)
    (tmp_path / "b.py").write_text("b = 2\n" * 50)
    edit = "--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-b = 1\n+EDITED\n"
    said = {"b.py": edit}
    turn.tree.settle(
        turn.changes("python gen.py a.py", edited={"a.py": 30, "b.py": 30}, budget=400, texts=said)
    )

    second = turn.changes(budget=400)
    assert list(second.diffs) == ["b.py"] and "EDITED" not in second.diffs["b.py"]
    turn.tree.settle(second)
    assert turn.tree.kept == {}


def test_without_a_checkout_or_a_commit_the_files_say_nothing(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "importer.py").write_text(AFTER)
    turn = Looked(plain)
    assert turn.tree.named("cat importer.py", str(plain)) == []
    assert turn.changes("cat importer.py", edited={"importer.py": 30}) == Changes()

    empty = tmp_path / "empty"
    empty.mkdir()
    subprocess.run(["git", "-C", str(empty), "init", "-q"], check=True, capture_output=True)
    (empty / "importer.py").write_text(AFTER)
    assert Looked(empty).changes("cat importer.py", edited={"importer.py": 30}) == Changes()


def test_a_turns_unreviewed_change_isnt_where_the_next_turn_starts_for_it(tmp_path):
    """A turn's edit waits for its review (it failed, or hasn't run) while the next turn begins and
    reads the file: the first turn's review still shows the change, from that turn's own start."""
    repository(tmp_path, {"f.py": BEFORE, "h.py": "h = 1\n"})
    first = Looked(tmp_path, time.time() - 300)
    (tmp_path / "h.py").write_text("h = 2\n")
    aged(tmp_path / "h.py", 290)
    first.tree.settle(first.changes(edited={"h.py": 30}))

    # The turn edits both files; no review of that has run when the next turn begins.
    (tmp_path / "f.py").write_text(AFTER)
    (tmp_path / "h.py").write_text("h = 3\n")
    aged(tmp_path / "f.py", 200)
    # The user edits one of them between the turns.
    (tmp_path / "h.py").write_text("h = 3\n# the user's\n")
    aged(tmp_path / "h.py", 100)
    tree = first.tree
    tree.turn(str(tmp_path), time.time() - 50)
    tree.note(tree.named("cat f.py h.py", str(tmp_path)))

    # The turn's end isn't known (its last message hasn't been read): the user's line, written
    # before the next turn began, is read as the turn's. With the end known it isn't shown.
    late = first.changes(edited={"f.py": 30, "h.py": 30})
    assert "+    return [parse(line) for line in lines if line]" in late.diffs["f.py"]
    assert "-h = 2" in late.diffs["h.py"] and "+h = 3" in late.diffs["h.py"]
    known = first.changes(edited={"f.py": 30, "h.py": 30}, ended=time.time() - 150)
    assert list(known.diffs) == ["f.py"] and known.dropped == {"f.py"}


def test_after_a_restart_an_earlier_turns_edits_keep_their_own_diffs(tmp_path):
    """Sensor quit before a turn's review and came back once the next turn had begun: the files
    can't say what the earlier turn started from, so its edit calls' diffs stand."""
    repository(tmp_path, {"f.py": BEFORE})
    (tmp_path / "f.py").write_text(AFTER)
    aged(tmp_path / "f.py", 100)
    began = time.time() - 200
    tree = Tree()
    tree.turn(str(tmp_path), time.time() - 50)

    late = tree.changes(
        {str(tmp_path / "f.py"): ("f.py", str(tmp_path), 30)}, [], 60_000, str(tmp_path), began
    )
    assert late.diffs == {} and late.dropped == set() and late.settled == {}


def test_a_record_let_go_for_room_isnt_replaced_by_the_commit(tmp_path, monkeypatch):
    """With more files than are remembered, one whose record is gone can't say: it is never
    compared with the commit instead, which would show old work as new, or a change twice."""
    monkeypatch.setattr(tree_module, "KEPT_FILES", 1)
    monkeypatch.setattr(tree_module, "START_FILES", 1)
    repository(tmp_path, {"a.py": "a = 1\n", "b.py": "b = 1\n", "m.py": "m = 1\n", "n.py": "n = 1\n"})
    # The user's own uncommitted work in two files: the turn's start has room for one.
    for name in ("m.py", "n.py"):
        (tmp_path / name).write_text(f"{name[0]} = 1\n# the user's, uncommitted\n")
        aged(tmp_path / name, 600)
    turn = Looked(tmp_path)
    for name in ("m.py", "n.py"):
        (tmp_path / name).write_text(f"{name[0]} = 1\n# the user's, uncommitted\n# the agent's\n")
    changes = turn.changes("python gen.py m.py n.py")
    assert len(changes.diffs) == 1 and "+# the user's" not in "".join(changes.diffs.values())

    # Two files shown, one record kept: the other isn't shown again from the commit.
    (tmp_path / "a.py").write_text("a = 2\n")
    (tmp_path / "b.py").write_text("b = 2\n")
    shown = turn.changes("python gen.py a.py b.py")
    assert sorted(shown.diffs) == ["a.py", "b.py"]
    turn.tree.settle(shown)
    assert turn.changes("python gen.py a.py b.py").diffs == {}
    (tmp_path / "a.py").write_text("a = 3\n")
    (tmp_path / "b.py").write_text("b = 3\n")
    after = turn.changes("python gen.py a.py b.py", edited={"a.py": 30, "b.py": 30})
    [(name, diff)] = after.diffs.items()
    assert f"-{name[0]} = 2" in diff and f"+{name[0]} = 3" in diff
    # The other's edit call's diff stands.
    assert len(after.dropped) == 1 and name in after.dropped


def test_a_files_whole_change_is_shown_past_one_edits_cap(tmp_path):
    repository(tmp_path, {"big.py": "x = 0\n"})
    turn = Looked(tmp_path)
    text = "".join(f"value_{n} = {n}  # a line of the generated table\n" for n in range(900))
    (tmp_path / "big.py").write_text(text)
    [diff] = turn.changes("python gen.py big.py", edited={"big.py": 20_000}).diffs.values()
    assert len(diff) > 30_000 and "(cut)" not in diff and "+value_899 = 899" in diff


def test_a_tracked_path_led_out_of_the_checkout_isnt_read(tmp_path):
    """A committed folder swapped for a link to somewhere else: the look at a turn's start doesn't
    follow it, so nothing from outside is remembered, or shown when the folder is real again."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "key").write_text("SECRET\n")
    project = tmp_path / "project"
    repository(project, {"x/key": "committed\n", "importer.py": BEFORE})
    (project / "x" / "key").unlink()
    (project / "x").rmdir()
    (project / "x").symlink_to(outside)
    aged(outside / "key", 600)
    turn = Looked(project)
    assert not any("SECRET" in (text or "") for text in turn.start.first.values())

    (project / "x").unlink()
    (project / "x").mkdir()
    (project / "x" / "key").write_text("the agent's\n")
    changes = turn.changes("python gen.py x/key", edited={"x/key": 30})
    assert "SECRET" not in "".join(changes.diffs.values())


def test_a_checkout_too_slow_to_look_at_says_nothing_rather_than_guess(tmp_path, monkeypatch):
    repository(tmp_path, {"importer.py": BEFORE})
    (tmp_path / "importer.py").write_text("# mine, not committed\n" + BEFORE)
    aged(tmp_path / "importer.py", 600)
    monkeypatch.setattr(tree_module, "LOOK_SECONDS", -1.0)
    turn = Looked(tmp_path)
    (tmp_path / "importer.py").write_text("# mine, not committed\n" + AFTER)
    changes = turn.changes("sed -i s/x/y/ importer.py", edited={"importer.py": 30})
    assert changes.diffs == {} and changes.dropped == set()


def test_a_turns_whole_change_runs_from_where_the_turn_started(tmp_path):
    """Whatever its reviews showed one after the other, the turn's whole change is each file from
    what the turn started from to what it holds now, and what was there before isn't the turn's."""
    repository(tmp_path, {"src/importer.py": BEFORE, "notes.txt": "old\n"})
    (tmp_path / "notes.txt").write_text("mine\n")
    aged(tmp_path / "notes.txt", 60)
    turn = Looked(tmp_path)
    (tmp_path / "src/importer.py").write_text(AFTER)
    turn.tree.settle(turn.changes("sed -i s/x/y/ src/importer.py"))
    (tmp_path / "src/importer.py").write_text(AFTER + "\n\ndef more():\n    pass\n")
    (tmp_path / "notes.txt").write_text("mine\nand the agent's\n")
    second = turn.changes("sed -i s/x/y/ src/importer.py notes.txt")
    assert "+def more():" in second.diffs["src/importer.py"]
    assert "+    return [parse(line) for line in lines if line]" not in second.diffs["src/importer.py"]
    turn.tree.settle(second)

    whole = turn.tree.whole(turn.folder, turn.began, 60_000)
    assert list(whole.diffs) == ["notes.txt", "src/importer.py"]
    assert whole.roots["src/importer.py"] == turn.folder
    assert "+    return [parse(line) for line in lines if line]" in whole.diffs["src/importer.py"]
    assert "+def more():" in whole.diffs["src/importer.py"]
    assert "+and the agent's" in whole.diffs["notes.txt"] and "old" not in whole.diffs["notes.txt"]
    # A file put back as the turn found it has nothing of the turn's.
    (tmp_path / "notes.txt").write_text("mine\n")
    assert list(turn.tree.whole(turn.folder, turn.began, 60_000).diffs) == ["src/importer.py"]
    # Only the files with room, the ones shown last first.
    assert list(turn.tree.whole(turn.folder, turn.began, 10).diffs) == ["src/importer.py"]
    # Once another turn began the files hold more than this one's work.
    turn.tree.turn(turn.folder, time.time())
    assert not turn.tree.whole(turn.folder, turn.began, 60_000).diffs
