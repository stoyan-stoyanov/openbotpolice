"""What a session's work changed in its files, as the files themselves say.

An agent changes files with its edit tool, whose calls record a diff, and with shell commands (a
script that rewrites a file, `sed -i`, a code generator), which record nothing. So a review's diff
is made from the files: the transcript says where to look (the files the batch's edit calls changed
and its shell commands name), and each file says what changed since a review last showed it.

A `Tree` is one session's memory of that, and all of it is kept by turn (`Start`). When a turn
begins the checkout is looked at once: the files that don't hold what the commit has (changed, or
not in it) are remembered as they are then: what the turn starts from. Each review of the turn then
records what it showed. So a file is compared with what a review of its own turn last showed, else
with what that turn started from: never with a commit it had moved on from before the turn, and
never with another turn's record. Work from before the turn, the user's or an earlier turn's,
isn't shown as the turn's; what an earlier turn changed and no review has read yet is never taken
for where that turn started; and a turn reviewed late isn't shown what was done after it.

Where the files can't say, the edit calls' own diffs stand and a command's change isn't seen, as
before any of this: no repository or commit, a checkout too big or too slow to look at, a binary or
large file, one outside the checkout or reached through a link, one git ignores, a file the turn
had changed before it was looked at, one changed since the turn ended, one whose record was let go
for room. Never a guess.

Git is asked only what reads its index, object store and ignore rules (`rev-parse`, `ls-tree`,
`ls-files`, `cat-file`, `check-ignore`). `git status` and `git diff` can run a filter the
repository's own config names, which the agent can write, and Sensor runs outside the agent's
sandbox. Whether a file differs from the commit is worked out here, by hashing it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from .transcripts import file_diff, relative

# A file bigger than this isn't read: its changes are left to the edit calls' own diffs.
MAX_FILE = 256 * 1024
# How many files one call can name, and how many of its words are looked at for them.
NAMED_PER_CALL, WORDS_PER_CALL = 40, 400
# What one turn remembers of the files its reviews showed, and of what it started from: how many
# files, and how much text in all. Past it a file's record is let go, and the file can't say.
KEPT_FILES, KEPT_CHARS = 400, 2_000_000
START_FILES, START_CHARS = 400, 2_000_000
# A checkout with more tracked files than this isn't looked at; one with more to read at a turn's
# start than this, or that takes longer, is looked at as far as that goes and carried on with at the
# next turn. Until it has been looked at whole its files can't say what a turn started from.
MAX_TRACKED, MAX_READ, LOOK_SECONDS = 20_000, 64 * 1024 * 1024, 3.0
# Untracked files listed at most, and files one review looks at beside the ones its edit calls name.
MAX_UNTRACKED, MAX_LOOKED = 20_000, 200
# The turns whose starting points are kept: the one under way and the ones still being reviewed.
KEPT_TURNS = 3
GIT_TIMEOUT = 5.0
# Paths given to one git command at most.
ASKED = 100
# The words of a call that may be a path: what's between spaces, quotes and shell punctuation.
WORD = re.compile(r"[^\s'\"`()<>|;&=,\[\]{}$*?!\\]+")


@cache
def git_command() -> str | None:
    """Git, when running it is safe: on a Mac without the developer tools `/usr/bin/git` is a
    stand-in that asks to install them."""
    found = shutil.which("git")
    if found == "/usr/bin/git" and sys.platform == "darwin":
        try:
            done = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
    return found


def git(
    root: str,
    *args: str,
    given: bytes | None = None,
    ok: tuple[int, ...] = (0,),
    timeout: float = GIT_TIMEOUT,
    literal: bool = False,
) -> bytes | None:
    """What a read-only git command printed in the checkout at `root`; None when it failed (an
    exit code not in `ok`, no git, too slow). `literal`: the paths given are paths, whatever they
    hold (`check-ignore` doesn't take that)."""
    command = git_command()
    if not command:
        return None
    env = {
        **os.environ,
        "LC_ALL": "C",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        # A blob a partial clone lacks is never fetched: no network, and no transport's command.
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "none",
        # An object is itself, never one a ref in the repository says to read in its place.
        "GIT_NO_REPLACE_OBJECTS": "1",
        **({"GIT_LITERAL_PATHSPECS": "1"} if literal else {}),
    }
    try:
        done = subprocess.run(
            [command, "-C", root, "-c", "core.fsmonitor=false", *args],
            input=given,
            stdin=None if given is not None else subprocess.DEVNULL,
            capture_output=True,
            timeout=min(GIT_TIMEOUT, max(0.1, timeout)),
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode in ok else None


def checkout(folder: str) -> str:
    """The checkout a folder is in: the nearest folder up from it with a `.git`; "" when none."""
    home = Path.home()
    for candidate in (Path(folder), *Path(folder).parents):
        if candidate == home or candidate == candidate.parent:
            return ""
        if (candidate / ".git").exists():
            return str(candidate)
    return ""


def full(folder: str, path: str) -> str:
    """A path as a tree knows it: whole, without `.` and `..`."""
    return os.path.normpath(os.path.join(folder, path))


def read(path: str) -> tuple[bool, bytes | None]:
    """A plain file's bytes, None when there's no such file; False first when it can't be said: a
    link, not a plain file, too big, not readable. Never read through a link put in its place."""
    try:
        opened = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (FileNotFoundError, NotADirectoryError):
        return True, None
    except OSError:
        return False, None
    try:
        status = os.fstat(opened)
        if not stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE:
            return False, None
        with os.fdopen(os.dup(opened), "rb") as file:
            data = file.read(MAX_FILE + 1)
    except OSError:
        return False, None
    finally:
        os.close(opened)
    return (True, data) if len(data) <= MAX_FILE else (False, None)


def text_of(data: bytes) -> str | None:
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def content(path: str) -> tuple[bool, str | None]:
    """A file's text, None when there's no such file; False first when it can't be said."""
    known, data = read(path)
    if not known or data is None:
        return known, None
    text = text_of(data)
    return text is not None, text


def modified(path: str) -> float | None:
    try:
        return os.lstat(path).st_mtime
    except OSError:
        return None


def blob_id(data: bytes, like: bytes) -> bytes:
    """A file's id as git gives it, in the hash the repository uses (`like` is one of its ids)."""
    digest = hashlib.sha256 if len(like) == 64 else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest().encode()


@dataclass
class Start:
    """One turn's files: what it started from, and what its reviews showed. It is that turn's
    alone: a later turn's starting points hold whatever this one changed."""

    # The commit; "" when there is none.
    base: str = ""
    # Whether the whole checkout was looked at when the turn began, so each file's starting point
    # can be said: what `first` holds, else the commit's, unless the file is in `unknown`.
    exact: bool = False
    # Whether the files the commit doesn't have were looked at too: one with no record then is new.
    untracked: bool = False
    # The files that didn't hold what the commit has when the turn began, as they were then; None
    # for one that wasn't there.
    first: dict[str, str | None] = field(default_factory=dict)
    size: int = 0
    # Files whose starting point can't be said: changed by the turn before it was looked at, not
    # text, too big, or one more than `first` has room for.
    unknown: set[str] = field(default_factory=set)
    # What each file held when a review of this turn last showed it; None for one that wasn't
    # there. Only what a review showed is here. `lost` are the files whose record was let go for
    # room.
    shown: dict[str, str | None] = field(default_factory=dict)
    shown_size: int = 0
    lost: set[str] = field(default_factory=set)
    # The path and folder each of those files was shown under.
    labels: dict[str, tuple[str, str]] = field(default_factory=dict)

    def keep(self, path: str, text: str | None) -> None:
        if path in self.first or path in self.unknown:
            return
        if len(self.first) >= START_FILES or self.size + len(text or "") > START_CHARS:
            self.unknown.add(path)
            return
        self.first[path] = text
        self.size += len(text or "")

    def show(self, path: str, text: str | None) -> None:
        if path in self.lost:
            return
        old = self.shown.pop(path, None)
        self.shown_size += len(text or "") - len(old or "")
        self.shown[path] = text
        while len(self.shown) > KEPT_FILES or (self.shown_size > KEPT_CHARS and len(self.shown) > 1):
            oldest = next(iter(self.shown))
            self.shown_size -= len(self.shown.pop(oldest) or "")
            self.labels.pop(oldest, None)
            # Let go for room: the file can't say now, rather than be compared with the commit.
            self.lost.add(oldest)


@dataclass
class Changes:
    """What one review shows of the files, and what it settles once it's done."""

    # Each file's diff by the path the review shows it under, and the folder that path is in.
    diffs: dict[str, str] = field(default_factory=dict)
    roots: dict[str, str] = field(default_factory=dict)
    # Edit calls' diffs that aren't shown as they are: the file's own diff stands in for them, now
    # or in a later review, or the file holds what a review already showed.
    dropped: set[str] = field(default_factory=set)
    # What each file this review shows holds now, and the files whose changes didn't fit it: each
    # with when the turn it belongs to began.
    settled: dict[str, tuple[float, str | None]] = field(default_factory=dict)
    left: dict[str, float] = field(default_factory=dict)
    # The path and folder each settled file is shown under.
    labels: dict[str, tuple[str, str]] = field(default_factory=dict)
    # When the latest of a turn's changed files was written (`Tree.whole`).
    latest: float = 0.0
    # The edit calls' diffs of files left for a later review, each with the path and folder it is
    # shown under: shown then if the file can't say what changed any more.
    kept: dict[str, tuple[str, str, str]] = field(default_factory=dict)


class Tree:
    """One session's files as its turns found them and its reviews saw them."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        # The checkout, and when the latest turn began.
        self.root = ""
        self.turn_at = 0.0
        # Each turn's files, by when it began.
        self.starts: dict[float, Start] = {}
        # Files whose changes didn't fit a review, for the session's next one, each with when its
        # turn began.
        self.waiting: dict[str, float] = {}
        # Their edit calls' diffs, which no review has shown yet.
        self.kept: dict[str, tuple[str, str, str]] = {}
        self._ignored: dict[str, bool] = {}
        # Tracked files known to hold what the commit has: their time, size and id then.
        self._clean: dict[str, tuple[int, int, bytes]] = {}
        # A checkout and commit with too many files to look at.
        self._big: tuple[str, str] | None = None

    def turn(self, folder: str, at: float, reviewed: bool = False) -> None:
        """The turn that began at `at` in `folder`: what it starts from is looked at now, once, so
        as soon as the turn is seen. `reviewed`: everything the session did before it has been
        reviewed, so the files its reviews showed are where this turn starts, as they are now."""
        with self.lock:
            self._start(folder, at, reviewed)

    def turn_of(self, at: float) -> float:
        """When the turn something happened in began, of the turns seen; 0.0 when none had."""
        with self.lock:
            return max((began for began in self.starts if began <= at), default=0.0)

    def _start(self, folder: str, at: float, reviewed: bool = False) -> Start:
        if at in self.starts:
            return self.starts[at]
        latest = at > self.turn_at
        if latest or not self.root:
            root = checkout(folder)
            if root != self.root:
                # Another checkout: nothing known of the last one says anything here.
                self.starts, self.waiting, self.kept = {}, {}, {}
                self._clean.clear()
            self.root = root
            self._ignored.clear()
        if latest:
            self.turn_at = at
        start = Start()
        deadline = time.monotonic() + LOOK_SECONDS
        if latest and reviewed and not self.waiting:
            self._carry(start, at)
        head = git(self.root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}") if self.root else None
        start.base = head.decode().strip() if head else ""
        if start.base:
            self._look(start, at, deadline)
        self.starts[at] = start
        while len(self.starts) > KEPT_TURNS:
            del self.starts[min(self.starts)]
        return start

    def _carry(self, start: Start, at: float) -> None:
        """Everything before the turn was reviewed, so a file an earlier turn's review showed starts
        this turn as it is now: someone else's change to it since isn't the turn's. That is what
        gives a file a starting point in a checkout that can't be looked at whole."""
        dirs: dict[str, bool] = {}
        for earlier in list(self.starts.values()):
            for path in earlier.shown:
                if path in start.first or path in start.unknown:
                    continue
                changed = modified(path)
                known, text = content(path) if self._inside(path, dirs) else (False, None)
                if known and (changed is None or changed < at):
                    start.keep(path, text)
                else:
                    # Not readable, or the turn has changed it already.
                    start.unknown.add(path)

    def _look(self, start: Start, at: float, deadline: float) -> None:
        """Looks at the checkout as a turn begins. A file that doesn't hold what the commit has
        (changed, or not in it) and that the turn hasn't changed yet is remembered as it is: the
        turn's starting point for it. What it can't finish in its time or its room it leaves for
        the next turn's look, and this turn's start isn't exact."""
        if self._big == (self.root, start.base):
            return

        def left() -> float:
            return deadline - time.monotonic()

        listed = git(self.root, "ls-tree", "-r", "-z", start.base, timeout=left())
        if listed is None:
            return
        if listed.count(b"\0") > MAX_TRACKED:
            self._big = (self.root, start.base)
            return
        staged = git(self.root, "ls-files", "-z", timeout=left())
        others = git(self.root, "ls-files", "-z", "-o", "--exclude-standard", timeout=left())
        if staged is None:
            return
        taken = 0
        committed: set[str] = set()
        dirs: dict[str, bool] = {}
        for entry in listed.split(b"\0"):
            meta, tab, name = entry.partition(b"\t")
            fields = meta.split()
            if not tab or len(fields) < 3:
                continue
            path = os.path.join(self.root, os.fsdecode(name))
            committed.add(path)
            if path in start.first or path in start.unknown:
                continue
            if fields[1] != b"blob" or fields[0] == b"120000":
                start.unknown.add(path)
                continue
            try:
                status = os.lstat(path)
            except OSError:
                # Gone before the turn did anything to it, or by it: either way not as committed.
                start.unknown.add(path)
                continue
            if not stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE or status.st_mtime >= at:
                # Changed since the turn began, so by the turn: what it held before can't be said,
                # even when it holds what the commit has again.
                start.unknown.add(path)
                continue
            mark = (status.st_mtime_ns, status.st_size, fields[2])
            if self._clean.get(path) == mark:
                continue
            if left() < 0:
                return
            # A tracked path can lead out of the checkout, through a folder swapped for a link.
            known, data = read(path) if self._inside(path, dirs) else (False, None)
            if data is None:
                start.unknown.add(path)
                continue
            taken += len(data)
            if taken > MAX_READ:
                return
            if blob_id(data, fields[2]) == fields[2]:
                self._clean[path] = mark
                continue
            self._clean.pop(path, None)
            text = text_of(data)
            if text is None:
                start.unknown.add(path)
            else:
                start.keep(path, text)
        # The files the commit doesn't have: added to the index, or untracked and not ignored.
        there = [os.path.join(self.root, os.fsdecode(name)) for name in staged.split(b"\0") if name]
        listed_others = others is not None and others.count(b"\0") <= MAX_UNTRACKED
        if others is not None and listed_others:
            there += [os.path.join(self.root, os.fsdecode(name)) for name in others.split(b"\0") if name]
        for path in dict.fromkeys(there):
            if path in committed or path in start.first or path in start.unknown:
                continue
            try:
                status = os.lstat(path)
            except OSError:
                start.unknown.add(path)
                continue
            if (
                not stat.S_ISREG(status.st_mode)
                or status.st_size > MAX_FILE
                or len(start.first) >= START_FILES
            ):
                start.unknown.add(path)
                continue
            if status.st_mtime >= at:
                # Changed by the turn already, or made by it: which can't be said from the file (a
                # file's birth time is new after `sed -i` too). An edit call that made it says so
                # (`made`).
                start.unknown.add(path)
                continue
            if left() < 0:
                return
            known, text = content(path) if self._inside(path, dirs) else (False, None)
            taken += len(text or "")
            if taken > MAX_READ:
                return
            if known and text is not None:
                start.keep(path, text)
            else:
                start.unknown.add(path)
        start.untracked = listed_others
        start.exact = True

    def _inside(self, path: str, dirs: dict[str, bool] | None = None) -> bool:
        """Whether a path is a file of the checkout's own: under it, also once links in its folders
        are followed, and not in a `.git` (however the file system spells it). `dirs` remembers the
        folders asked about, for one look."""
        root = self.root.rstrip("/") + "/"
        if not self.root or not path.startswith(root):
            return False
        if any(part.lower() == ".git" for part in path[len(root) :].split("/")):
            return False
        folder = os.path.dirname(path)
        if dirs is not None and folder in dirs:
            return dirs[folder]
        real = os.path.realpath(self.root).rstrip("/") + "/"
        inside = (os.path.realpath(folder).rstrip("/") + "/").startswith(real)
        if dirs is not None:
            dirs[folder] = inside
        return inside

    def named(self, text: str, folder: str) -> list[str]:
        """The files a call names: its words that are files in the checkout, or were when the turn
        began or a review of it last looked, read against the call's folder and then the
        checkout's."""
        with self.lock:
            if not self.root:
                return []
            latest = self.starts.get(self.turn_at) or Start()
            found: list[str] = []
            dirs: dict[str, bool] = {}
            for word in list(dict.fromkeys(WORD.findall(text)))[:WORDS_PER_CALL]:
                word = word.rstrip(".:")
                if not word or word.startswith(("-", "~")) or len(word) > 400:
                    continue
                for base in dict.fromkeys((folder or self.root, self.root)):
                    path = full(base, word)
                    if path in found or not self._inside(path, dirs):
                        continue
                    try:
                        plain = stat.S_ISREG(os.lstat(path).st_mode)
                    except OSError:
                        plain = False
                    if plain or path in latest.shown or path in latest.first:
                        found.append(path)
                        break
                if len(found) >= NAMED_PER_CALL:
                    break
            return found

    def _ask_ignored(self, names: list[str]) -> set[str] | None:
        # Exit 1 says none of them is ignored.
        given = "\0".join(names).encode() + b"\0"
        listed = git(self.root, "check-ignore", "-z", "--stdin", given=given, ok=(0, 1))
        return None if listed is None else set(listed.decode(errors="replace").split("\0"))

    def _shown(self, paths: list[str]) -> list[str]:
        """The paths that may be shown: not the untracked files git ignores (a `.env`, a log, build
        output), and not one git can't answer for (in a submodule, past a link)."""
        new = {path: os.path.relpath(path, self.root) for path in paths if path not in self._ignored}
        if new:
            ignored = self._ask_ignored(list(new.values()))
            if ignored is not None:
                self._ignored.update({path: name in ignored for path, name in new.items()})
            else:
                # One path git refuses fails them all: each is asked for by itself.
                for path, name in list(new.items())[:NAMED_PER_CALL]:
                    one = self._ask_ignored([name])
                    self._ignored[path] = one is None or name in one
        return [path for path in paths if self._ignored.get(path) is False]

    def _at_base(self, paths: list[str], base: str) -> dict[str, tuple[bool, str | None]]:
        """Files as a commit has them: each one's text, None when the commit doesn't have it, False
        first when it can't be said. A path git didn't answer for isn't in it."""
        found: dict[str, tuple[bool, str | None]] = {}
        blobs: dict[str, str] = {}
        for index in range(0, len(paths), ASKED):
            names = {os.path.relpath(path, self.root): path for path in paths[index : index + ASKED]}
            listed = git(self.root, "ls-tree", "-z", "-l", base, "--", *names, literal=True)
            if listed is None:
                continue
            found.update(dict.fromkeys(names.values(), (True, None)))
            for entry in listed.split(b"\0"):
                meta, tab, name = entry.partition(b"\t")
                fields = meta.split()
                path = names.get(os.fsdecode(name)) if tab else None
                if not path or len(fields) < 4:
                    continue
                plain = fields[1] == b"blob" and fields[0] != b"120000" and fields[3].isdigit()
                if plain and int(fields[3]) <= MAX_FILE:
                    blobs[path] = fields[2].decode()
                found[path] = (False, None)
        if not blobs:
            return found
        ids = list(dict.fromkeys(blobs.values()))
        printed = git(self.root, "cat-file", "--batch", given=("\n".join(ids) + "\n").encode()) or b""
        texts: dict[str, str | None] = {}
        at = 0
        for blob in ids:
            # `<id> blob <size>`, a line, then that many bytes and a line's end.
            end = printed.find(b"\n", at)
            header = printed[at:end].split() if end >= 0 else []
            if len(header) != 3 or header[0].decode() != blob or header[1] != b"blob":
                break
            size = int(header[2])
            texts[blob] = text_of(printed[end + 1 : end + 1 + size])
            at = end + 1 + size + 1
        for path, blob in blobs.items():
            if texts.get(blob) is not None:
                found[path] = (True, texts[blob])
        return found

    def note(self, paths: list[str]) -> None:
        """Files a call just named. Where the turn's start can't say what one held (a checkout not
        looked at whole) and the turn hasn't changed it yet, it is remembered as it is: what the
        turn starts from for it."""
        with self.lock:
            start = self.starts.get(self.turn_at)
            if not self.root or start is None or (start.exact and start.untracked):
                return
            dirs: dict[str, bool] = {}
            for path in self._shown([p for p in paths if self._inside(p, dirs)]):
                if path in start.shown or path in start.lost or path in start.first or path in start.unknown:
                    continue
                changed = modified(path)
                if changed is None or changed >= self.turn_at:
                    continue
                known, text = content(path)
                if known:
                    start.keep(path, text)

    def made(self, paths: list[str]) -> None:
        """Files an edit call just made, by its own record. Where the turn's start can't say what
        one held (the turn was seen after the call ran, or the checkout wasn't looked at whole), it
        started from nothing: what the call's own diff says too."""
        with self.lock:
            start = self.starts.get(self.turn_at)
            if not self.root or start is None:
                return
            for path in paths:
                said = start.exact and start.untracked and path not in start.unknown
                if said or path in start.first or path in start.shown or path in start.lost:
                    continue
                # A helper's lines can be read after the next turn began: a file not changed since
                # then was made in an earlier turn, and is there as this one starts.
                changed = modified(path)
                if changed is not None and changed < self.turn_at:
                    continue
                if self._inside(path) and len(start.first) < START_FILES:
                    start.unknown.discard(path)
                    start.first[path] = None

    def changes(
        self,
        edited: dict[str, tuple[str, str, int]],
        named: list[str],
        budget: int,
        folder: str,
        began: float,
        ended: float = 0.0,
        texts: dict[str, str] | None = None,
    ) -> Changes:
        """What a review shows of the files, for a batch of the turn that began at `began`, and
        ended at `ended` when that is known. `edited` are the files the batch's edit calls
        changed, each with the path and folder its diff is shown under and that diff's size;
        `named` the files its shell commands name. Each file's diff runs from what a review of the
        turn last showed, or what the turn started from, to what it holds now, and stands in for
        its edit calls' diffs. Where that can't be said the edit calls' diffs stand, and nothing
        is taken as shown: also for a file changed since the turn ended or the next one began,
        which holds more than this turn's work. `texts` are the edit calls' diffs themselves:
        one whose file is left for a later review is kept, and shown then if the file can't say
        any more. Nothing is settled until `settle`."""
        out = Changes()
        texts = texts or {}
        total = 0

        def stands(path: str, turn: float, mine: tuple[str, str, int] | None) -> None:
            """The file can't say: its edit calls' diffs stand, with the ones kept while it
            waited for a review with room."""
            nonlocal total
            total += mine[2] if mine else 0
            if (held := self.kept.get(path)) is None:
                return
            if total and total + len(held[2]) > budget:
                out.left[path] = turn
                return
            total += len(held[2])
            out.diffs[held[0]] = "\n".join(text for text in (held[2], texts.get(path, "")) if text)
            out.roots[held[0]] = held[1]

        with self.lock:
            if not self.root or not self._start(folder, began).base:
                return out
            dirs: dict[str, bool] = {}
            # A review looks at so many files beside the ones its edit calls changed; the rest wait.
            others = [p for p in dict.fromkeys([*self.waiting, *named]) if p not in edited]
            later = set(others[MAX_LOOKED:])
            out.left = {path: self.waiting.get(path, began) for path in others[MAX_LOOKED:]}
            look = [*self.waiting, *edited, *named]
            look = [p for p in dict.fromkeys(look) if p not in later and self._inside(p, dirs)]
            ok = set(self._shown(look))
            labels: dict[str, str] = {}
            # Each file that can say what it holds, with what it held: `ask` for the commit's.
            cases: list[tuple[str, str, str, float, str | None, str | None]] = []
            starts: dict[float, Start] = {}
            ask: dict[str, list[str]] = {}
            for path in look:
                mine = edited.get(path)
                label, root = mine[:2] if mine else (relative(path, folder), folder)
                # A file left by an earlier review is its own turn's, whichever turn this batch is.
                turn = self.waiting.get(path, began)
                start = starts[turn] = starts.get(turn) or self._start(folder, turn)
                # From then on the file holds more than the turn's work: the turn's end, where
                # it's known, and the next turn's start.
                ends = [b for b in self.starts if b > turn] + ([ended] if ended and turn == began else [])
                until = min(ends, default=0.0)
                same = labels.setdefault(label, path) == path
                known, now = (
                    content(path) if same and path in ok and path not in start.lost else (False, None)
                )
                changed = modified(path) if known else None
                old: str | None = None
                if known and until and changed is not None and changed >= until:
                    known = False
                elif known and path in start.shown:
                    old = start.shown[path]
                elif known and changed is not None and changed < turn:
                    # Not changed in this turn: nothing of the turn's to read in it.
                    known = False
                elif known and path in start.first:
                    old = start.first[path]
                elif known and (not start.exact or path in start.unknown):
                    known = False
                elif known:
                    ask.setdefault(start.base, []).append(path)
                if known:
                    cases.append((path, label, root, turn, now, old))
                else:
                    stands(path, turn, mine)
            committed: dict[str, tuple[bool, str | None]] = {}
            for base, paths in ask.items():
                committed.update(self._at_base(paths, base))
            asked = {path for paths in ask.values() for path in paths}
            for path, label, root, turn, now, old in cases:
                mine = edited.get(path)
                if path in asked:
                    known, old = committed.get(path, (False, None))
                    if known and old is None and not starts[turn].untracked:
                        # Not the commit's, and whether it was already there wasn't looked at.
                        known = False
                    if not known:
                        stands(path, turn, mine)
                        continue
                if mine:
                    out.dropped.add(label)
                # One file's change in full, as far as a review has room for.
                diff = "" if now == old else file_diff(label, old, now, budget)
                out.labels[path] = (label, root)
                if not diff:
                    # Shown already, changed and put back, or nothing to read in it: the empty
                    # file a command's `>` makes while the command still runs.
                    out.settled[path] = (turn, now)
                    continue
                if total and total + len(diff) > budget:
                    out.left[path] = turn
                    before = self.kept.get(path, (label, root, ""))[2]
                    if text := "\n".join(t for t in (before, texts.get(path, "")) if t):
                        out.kept[path] = (label, root, text[:budget])
                    continue
                total += len(diff)
                out.settled[path] = (turn, now)
                out.diffs[label], out.roots[label] = diff, root
        return out

    def whole(self, folder: str, began: float, budget: int) -> Changes:
        """Everything the turn that began at `began` changed so far in the files its reviews
        showed: each file's diff from what the turn started from to what it holds now, the files
        shown last first while there is room. Only for the turn under way: once another began,
        the files hold more than this one's work. A file that can't say what it held or holds is
        left out, and nothing is settled."""
        out = Changes()
        with self.lock:
            start = self.starts.get(began)
            if not self.root or start is None or not start.base or began != self.turn_at:
                return out
            dirs: dict[str, bool] = {}
            paths = [path for path in reversed(start.shown) if self._inside(path, dirs)]
            ok = set(self._shown(paths))
            # A file's starting point is what the turn's look remembered, else the commit's.
            ask = [
                p
                for p in paths
                if p in ok and p not in start.first and start.exact and p not in start.unknown
            ]
            committed = self._at_base(ask, start.base) if ask else {}
            found: dict[str, tuple[str, str]] = {}
            total = 0
            for path in paths:
                if path not in ok or (path not in start.first and path not in committed):
                    continue
                known, old = (True, start.first[path]) if path in start.first else committed[path]
                if known and old is None and path not in start.first and not start.untracked:
                    # Not the commit's, and whether it was already there wasn't looked at.
                    known = False
                said, now = content(path) if known else (False, None)
                if not said or now == old:
                    continue
                label, root = start.labels.get(path) or (relative(path, folder), folder)
                diff = file_diff(label, old, now, budget)
                if label in found or (total and total + len(diff) > budget):
                    continue
                total += len(diff)
                found[label] = (diff, root)
                out.latest = max(out.latest, modified(path) or 0.0)
            for label in sorted(found):
                out.diffs[label], out.roots[label] = found[label]
        return out

    def settle(self, changes: Changes) -> None:
        """The review that showed `changes` is done: its files are as it showed them."""
        with self.lock:
            for path, (turn, text) in changes.settled.items():
                if turn in self.starts:
                    self.starts[turn].show(path, text)
                    if path in changes.labels and path in self.starts[turn].shown:
                        self.starts[turn].labels[path] = changes.labels[path]
            self.waiting = dict(changes.left)
            kept = {**self.kept, **changes.kept}
            self.kept, size = {}, 0
            for path in self.waiting:
                if path in kept and (size := size + len(kept[path][2])) <= KEPT_CHARS:
                    self.kept[path] = kept[path]
