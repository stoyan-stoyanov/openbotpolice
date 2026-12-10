"""The folders sessions run in: which are throwaway, and which repository each belongs to."""

from __future__ import annotations

import tempfile
from pathlib import Path

# Throwaway folders: scripts, evals and headless runs work here, and the user rarely does. A project
# in one isn't watched until the user turns it on.
TEMPORARY = (
    "/tmp/",
    "/private/tmp/",
    "/var/tmp/",
    "/private/var/tmp/",
    "/var/folders/",
    "/private/var/folders/",
    tempfile.gettempdir().rstrip("/") + "/",
)


def temporary(path: str) -> bool:
    return (path.rstrip("/") + "/").startswith(TEMPORARY)


def git_repository(folder: str) -> str | None:
    """The repository a folder belongs to, as git on disk says: its main checkout, for a worktree
    of it too (a worktree's `.git` file points into `<main>/.git/worktrees/`), or for a folder
    inside it. None when no repository holds it, or it can't be read. `agents.repository` also
    knows worktrees that are gone."""
    home = Path.home()
    for candidate in (Path(folder), *Path(folder).parents):
        if candidate == home or candidate == candidate.parent:
            return None
        marker = candidate / ".git"
        try:
            if marker.is_dir():
                return str(candidate)
            if marker.is_file():
                gitdir = marker.read_text(errors="replace").strip().removeprefix("gitdir:").strip()
                # Git writes it relative to the worktree when asked to (`worktree.useRelativePaths`).
                where = str((candidate / gitdir).resolve())
                main, found, _ = where.partition("/.git/worktrees/")
                return main if found else str(candidate)
        except OSError:
            return None
    return None
