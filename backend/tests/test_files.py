"""Reading session files, and the repository a session's folder belongs to."""

from __future__ import annotations

from sensor.agents import repository


def test_repository_of_a_worktree_with_a_relative_gitdir(tmp_path):
    main = tmp_path / "work" / "app"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    worktree = tmp_path / "work" / "app-wt"
    worktree.mkdir(parents=True)
    # What `git worktree add --relative-paths` writes.
    (worktree / ".git").write_text("gitdir: ../app/.git/worktrees/wt\n")
    assert repository(str(worktree)) == str(main)


def test_repository_of_a_folder_inside_an_emptied_codex_worktree(tmp_path):
    main = tmp_path / "work" / "agentcouch"
    (main / ".git").mkdir(parents=True)
    alive = tmp_path / ".codex" / "worktrees" / "1111" / "agentcouch"
    alive.mkdir(parents=True)
    (alive / ".git").write_text(f"gitdir: {main}/.git/worktrees/a1\n")
    gone = tmp_path / ".codex" / "worktrees" / "2222" / "agentcouch" / "backend"
    assert repository(str(gone)) == str(main)


def test_reading_lines_stops_at_the_size_it_was_given(tmp_path):
    """A line longer than a chunk was read past the size asked for, so lines after it were read
    twice: once as history up to a stream's offset, and again from that offset."""
    from sensor.files import lines_before, read_lines

    path = tmp_path / "session.jsonl"
    path.write_bytes(b"AAAAAAAAA\nBB\nCC\n")
    assert read_lines(str(path), 0, 10, chunk=8) == (["AAAAAAAAA"], 10)
    assert list(lines_before(str(path), 10, chunk=8)) == [["AAAAAAAAA"]]
