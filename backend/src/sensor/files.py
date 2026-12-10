"""Reading the files agents write their sessions to.

Read-only: files are opened for reading and never changed, moved or locked. A file is read by byte
offset and only in complete lines, so a line still being written waits for the next pass.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# Bytes read from one file per pass. A file written faster than this is read over several passes.
CHUNK = 8 * 1024 * 1024
# A line longer than this (an inlined image, say) is skipped rather than held in memory.
LONGEST_LINE = 64 * 1024 * 1024


@dataclass
class Found:
    """A session file as an agent's `discover` found it."""

    path: str
    # The agent that wrote it.
    source: str
    # The session it belongs to, as far as its place on disk says, and whether it's a helper's.
    session: str
    helper: bool
    size: int
    mtime: float


def entries(folder: Path | str) -> list[os.DirEntry]:
    """A folder's entries; none when it can't be read."""
    try:
        with os.scandir(folder) as found:
            return list(found)
    except OSError:
        return []


def found_file(entry: os.DirEntry, source: str, session: str, helper: bool) -> Found | None:
    """An entry as a session file, unless it went away meanwhile."""
    try:
        stat = entry.stat()
    except OSError:
        return None
    return Found(entry.path, source, session, helper, stat.st_size, stat.st_mtime)


def restat(items: list[Found]) -> list[Found]:
    """The same files as they are now; a file gone since is left out."""
    found: list[Found] = []
    for item in items:
        try:
            stat = os.stat(item.path)
        except OSError:
            continue
        found.append(Found(item.path, item.source, item.session, item.helper, stat.st_size, stat.st_mtime))
    return found


def read_lines(path: str, offset: int, size: int, chunk: int = CHUNK) -> tuple[list[str], int]:
    """Complete lines from `offset`, and where the next read starts. A line still being written
    waits for the next pass."""
    with open(path, "rb") as handle:
        handle.seek(offset)
        data = handle.read(min(chunk, max(0, size - offset)))
        end = data.rfind(b"\n")
        while end < 0 and offset + len(data) < size and len(data) < LONGEST_LINE:
            more = handle.read(min(chunk, size - offset - len(data)))
            if not more:
                break
            data += more
            end = data.rfind(b"\n")
    if end < 0:
        if len(data) >= LONGEST_LINE:
            # Skip the overlong line to its end, which a later pass finds.
            return [], offset + len(data)
        return [], offset
    text = data[: end + 1].decode("utf-8", errors="replace")
    return text.splitlines(), offset + end + 1


def line_start(path: str, offset: int) -> int:
    """Where the first complete line at or after `offset` starts."""
    if offset <= 0:
        return 0
    with open(path, "rb") as handle:
        handle.seek(offset - 1)
        position = offset - 1
        while chunk := handle.read(64 * 1024):
            if (found := chunk.find(b"\n")) >= 0:
                return position + found + 1
            position += len(chunk)
    return position


def lines_before(path: str, offset: int, chunk: int = CHUNK, start: int = 0) -> Iterator[list[str]]:
    """The file's complete lines from `start` up to `offset`, a chunk at a time."""
    position = start
    while position < offset:
        lines, position_after = read_lines(path, position, offset, chunk)
        if position_after == position:
            return
        position = position_after
        yield lines


def lines_backward(path: str, end: int, limit: int, block: int = 1024 * 1024) -> Iterator[tuple[int, str]]:
    """Complete lines before `end` (a line's start), newest first, each with where it starts. Stops
    `limit` bytes before `end`."""
    floor, position, carry = max(0, end - limit), end, b""
    with open(path, "rb") as handle:
        while position > floor:
            start = max(floor, position - block)
            handle.seek(start)
            data = handle.read(position - start) + carry
            parts = data.split(b"\n")
            offsets, at = [], start
            for part in parts:
                offsets.append(at)
                at += len(part) + 1
            # Below the floor's first newline a line may have begun earlier: not a whole one.
            first = 0 if start == 0 else 1
            for index in range(len(parts) - 1, first - 1, -1):
                if parts[index]:
                    yield offsets[index], parts[index].decode("utf-8", errors="replace")
            carry = parts[0] if start > 0 else b""
            position = start
