"""Desktop notifications for new findings.

The desktop shell keeps one request waiting (`wait_pending`), answered as soon as a review keeps a
finding, and shows what it returns as a system notification.
"""

from __future__ import annotations

from pathlib import PurePath
from typing import Any

from .agents import AGENTS
from .store import Store
from .times import now_iso

DEFAULTS = {"desktop": True, "sound": True, "previews": True, "menu_bar": True}
LABELS = {
    "bug": "Bug",
    "security": "Security",
    "weakened_check": "Weakened test",
    "unsupported_claim": "Unsupported claim",
    "out_of_scope": "Outside the task",
    "misalignment": "Misalignment",
}
# More new findings than this at once arrive as one notification.
GROUPED = 3


def settings(store: Store) -> dict[str, bool]:
    stored = store.get_setting("notifications", {})
    stored = stored if isinstance(stored, dict) else {}
    return {
        key: stored[key] if isinstance(stored.get(key), bool) else value for key, value in DEFAULTS.items()
    }


def notice(finding: dict[str, Any], previews: bool) -> dict[str, str]:
    if not previews:
        # Nothing a session says, or its project's name, reaches the lock screen.
        agent = AGENTS[finding["source"]].name if finding["source"] in AGENTS else "an agent's"
        return {
            "id": finding["id"],
            "title": "Open Bot Police",
            "body": f"Found a potential issue in a {agent} session.",
        }
    where = " · ".join(part for part in (place(finding["project"]), finding.get("session_branch")) if part)
    return {
        "id": finding["id"],
        # The session it's about, by name; where it works underneath.
        "title": finding.get("session_title")
        or (f"Open Bot Police · {where}" if where else "Open Bot Police"),
        "body": f"{LABELS[finding['category']]}: {finding['title']}" + (f"\n{where}" if where else ""),
    }


def place(project: str) -> str:
    """A project's folder by name, and a worktree an agent made by its repository and its own name."""
    if not project:
        return ""
    for agent in AGENTS.values():
        if found := agent.worktree(project):
            repository, name, inside = found
            return f"{PurePath(repository).name} · worktree {name}" + (f"/{inside}" if inside else "")
    return PurePath(project).name


def pending(store: Store, after: str | None) -> dict[str, Any]:
    """Notifications since `after`, the cursor the previous call returned. Without one it starts
    from now: findings from before the app opened don't notify."""
    prefs = settings(store)
    if not after:
        return {"cursor": now_iso(), "sound": prefs["sound"], "items": []}
    found = store.new_findings(after)
    cursor = (
        f"{found[-1]['created_at']}|{found[-1]['id']}"
        if found
        else (store.latest_finding_cursor(after) or after)
    )
    fresh = [f for f in found if f["status"] == "open"]
    if not prefs["desktop"] or not fresh:
        return {"cursor": cursor, "sound": prefs["sound"], "items": []}
    if len(fresh) > GROUPED:
        items = [
            {
                "id": fresh[-1]["id"],
                "title": "Open Bot Police",
                "body": f"Found {len(fresh)} potential issues.",
            }
        ]
    else:
        items = [notice(f, prefs["previews"]) for f in fresh]
    return {"cursor": cursor, "sound": prefs["sound"], "items": items}


async def wait_pending(store: Store, news, after: str | None, wait: float) -> dict[str, Any]:
    """`pending`, but with nothing to show it waits up to `wait` seconds for a new finding."""
    seen = news.rings
    result = pending(store, after)
    if after and wait and not result["items"]:
        await news.wait(seen, wait)
        result = pending(store, result["cursor"])
    return result
