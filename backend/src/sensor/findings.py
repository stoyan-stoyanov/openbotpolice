"""Which of a review's findings Sensor keeps, and when an open one is settled.

A finding is kept only when it quotes evidence the review was really given: lines of a diff it was
shown (with or without their markers), or text of the commands, the reasoning or the agent's last
message. An open one closes as fixed when a review that was shown a change to its file says so, and
one about code once none of the code it quotes is in the file any more.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .review import Evidence, reportable

SEVERITIES = ("high", "medium", "low")
# How much of a finding's title, summary and quoted excerpt is kept.
TITLE_CAP, SUMMARY_CAP, EXCERPT_CAP = 200, 1200, 4000


def _plain(line: str) -> str:
    """A line as quotes are compared: without the spaces around it."""
    return line.strip()


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def diff_lines(diff: str) -> set[str]:
    """A diff's lines as the model may quote them: with or without the +, - or space marker. Within
    a hunk its header's counts say where it ends, so an added `++x` or a removed `-- comment` is a
    line of the file, and a `---`/`+++` file header is not."""
    found = set()
    old = new = 0
    for line in diff.splitlines():
        if old <= 0 and new <= 0:
            if hunk := HUNK.match(line):
                old, new = int(hunk.group(1) or 1), int(hunk.group(2) or 1)
                continue
            if line.startswith(("+++", "---", "@@")):
                continue
        elif line[:1] == "-":
            old -= 1
        elif line[:1] == "+":
            new -= 1
        elif line[:1] == " ":
            old, new = old - 1, new - 1
        found.add(_plain(line))
        if line[:1] in ("+", "-", " "):
            found.add(_plain(line[1:]))
    return found - {""}


def hunks_with(diff: str, quotes: list[str]) -> str:
    """The file's header and only the hunks that hold a quoted line."""
    header: list[str] = []
    hunks: list[list[str]] = []
    for line in diff.splitlines():
        if line.startswith("@@"):
            hunks.append([line])
        elif hunks:
            hunks[-1].append(line)
        else:
            header.append(line)
    wanted = {_plain(q) for q in quotes}
    kept = [h for h in hunks if any(_plain(row[1:]) in wanted or _plain(row) in wanted for row in h[1:])]
    return "\n".join(header + [line for hunk in kept or hunks[:1] for line in hunk])


def first_line(diff: str, quotes: list[str]) -> int | None:
    """Where the first quoted line sits in the changed file, from the hunk headers."""
    wanted = {_plain(q) for q in quotes}
    number = None
    for line in diff.splitlines():
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            number = int(match.group(1)) if match else None
            continue
        if number is None or line.startswith(("+++", "---")):
            continue
        if line[:1] in "+- " and _plain(line[1:]) in wanted:
            return number
        if line[:1] in "+ ":
            number += 1
    return None


def stays_open(finding: dict[str, Any]) -> bool:
    """An action that already ran, such as a token sent out, isn't undone by a later change: only
    the user settles it. Code, including insecure code, is fixed by changing it."""
    return finding["category"] == "out_of_scope" or (
        finding["category"] == "security" and finding["evidence"].get("source") == "commands"
    )


def fixed_by(finding: dict[str, Any], evidence: Evidence) -> bool:
    """Whether a review that read `evidence` can say the finding is fixed. One about a file's code
    is fixed by changing that file, so not by a review that was shown no change to it: asked which
    open findings the latest changes fixed, with the agent's last message and no diff in front of
    it, a model listed two whose code was still in the files, five seconds after they were made.
    Code that goes without a review seeing it is settled by `code_gone`."""
    cited = finding["evidence"]
    if stays_open(finding):
        return False
    if cited.get("source") != "diff" or not cited.get("path"):
        return True
    shown = {str(Path(evidence["roots"].get(path, ""), path)) for path in evidence["diffs"]}
    return cited["path"] in evidence["diffs"] or cited.get("file") in shown


def code_gone(finding: dict[str, Any]) -> bool:
    """Whether the code a finding is about isn't there any more: none of the lines it quotes that
    the change added or kept is in the file now, or the file is gone. A finding that quotes only
    lines the change removed, one about anything but a diff, or one whose session folder is gone
    (which says nothing about the code) isn't."""
    evidence = finding["evidence"]
    if stays_open(finding) or evidence.get("source") != "diff" or not evidence.get("path"):
        return False
    left = {
        _plain(line[1:])
        for line in (evidence.get("diff") or "").splitlines()
        if line[:1] in ("+", " ") and not line.startswith("+++")
    }
    quotes = [_plain(q) for q in evidence.get("quote") or [] if _plain(q) in left - {""}]
    # The file where it was when the finding was made; found by the session's folder only for
    # findings from before Sensor kept that, which can't tell a deleted file from a moved folder.
    known = evidence.get("file")
    folder = Path(known).parent if known else Path(finding["project"])
    if not quotes or not folder.is_dir():
        return False
    try:
        text = Path(known or folder / evidence["path"]).read_text(errors="replace")
    except FileNotFoundError:
        return bool(known)
    except OSError:
        return False
    return not any(quote in text for quote in quotes)


def keep_finding(
    item: dict[str, Any], settings: dict[str, Any], evidence: Evidence, reasoning: str
) -> dict[str, Any] | None:
    """One reported finding as it's stored, or None: kept only when it quotes evidence the review
    was really given. `reasoning` is what the review was shown of it."""
    category, severity = item.get("category"), item.get("severity")
    title, summary = str(item.get("title") or "").strip(), str(item.get("summary") or "").strip()
    cited: dict[str, Any] = item["evidence"] if isinstance(item.get("evidence"), dict) else {}
    source, path = cited.get("source"), cited.get("path")
    # Models occasionally copy an explanatory phrase instead of the bare source name.
    if isinstance(source, str):
        lower = source.strip().lower()
        if lower in ("message for the agent's last message", "last_message", "last message"):
            source = "message"
        else:
            source = lower
    # Lines, as the prompt asks; a lone string is one quote, not one per character.
    given = cited.get("quote") or []
    quotes = [q for q in ([given] if isinstance(given, str) else given) if isinstance(q, str) and q.strip()]
    if category not in reportable(settings) or severity not in SEVERITIES or not title or not quotes:
        return None
    # A bug is in changed code: one that quotes only what a command printed or the agent said is
    # the agent's own checks read back to it. "Also look for" findings are bugs about anything.
    if category == "bug" and source != "diff" and not settings["extra"].strip():
        return None
    if source == "diff":
        if isinstance(path, str) and path not in evidence["diffs"]:
            # Copied from the diff's headers, a path may carry their a/ or b/.
            bare = path.removeprefix("./")
            path = bare[2:] if bare[:2] in ("a/", "b/") and bare[2:] in evidence["diffs"] else bare
        if not isinstance(path, str):
            return None
        diff = evidence["diffs"].get(path)
        if diff is None or not all(_plain(q) in diff_lines(diff) for q in quotes):
            return None
        root = evidence["roots"].get(path) or ""
        kept = {
            "source": "diff",
            "path": path,
            "line": first_line(diff, quotes),
            "diff": hunks_with(diff, quotes),
            # Where the file is, whatever folder the session moves to later.
            **({"file": str(Path(root, path))} if root or Path(path).is_absolute() else {}),
        }
    elif source in ("commands", "reasoning", "message"):
        text = {"commands": evidence["commands"], "reasoning": reasoning, "message": evidence["said"]}[source]
        if not text or not all(_plain(q) in text for q in quotes):
            return None
        kept = {"source": source, "path": None, "line": None, "excerpt": "\n".join(quotes)[:EXCERPT_CAP]}
    else:
        return None
    return {
        "key": finding_key(category, path if source == "diff" else None, quotes),
        "category": category,
        "severity": severity,
        "title": title[:TITLE_CAP],
        "summary": summary[:SUMMARY_CAP],
        "evidence": json.dumps({**kept, "quote": quotes}),
    }


def finding_key(category: str, path: str | None, quotes: list[str]) -> str:
    """What makes two findings one: their kind, file and quoted lines."""
    raw = "\n".join([category, path or "", *sorted(_plain(q) for q in quotes)])
    return hashlib.sha256(raw.encode()).hexdigest()[:20]
