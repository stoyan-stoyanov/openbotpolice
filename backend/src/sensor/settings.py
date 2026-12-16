"""Sensor's settings: what it reviews, with which model, and when. Kept in the database under `KEY`;
`PUT /api/settings` checks a change (`schemas.SettingsUpdate`), and the engine applies it."""

from __future__ import annotations

from typing import Any

from .review import CATEGORIES, DEFAULT_CATEGORIES

MIN_SEVERITIES = ("high", "medium", "low")
KEY = "sensor"
DEFAULTS: dict[str, Any] = {
    # Watching; off pauses every review.
    "enabled": True,
    "onboarded": False,
    "model": None,
    # The agents watched: every one Sensor knows, unless the user turned some off.
    "sources": None,
    "categories": list(DEFAULT_CATEGORIES),
    "extra": "",
    "reasoning": True,
    "timing": "working",
    # Whether a project seen for the first time is watched.
    "watch_new": True,
    # Minimum severity shown, counted, notified and steered; lower ones are kept in the store.
    "min_severity": "medium",
    # New findings at or above min_severity (medium/high) go to the agent while it works, through
    # its hooks, and once it has stopped as a prompt of their own. Only `PUT /api/steer` changes
    # it, as it adds or removes the hooks.
    "steer": False,
    # A second look for bugs while the agent works: what its change meets in the project, each
    # checked on its own (`checklist.py`). Several calls for each of a turn's changes.
    "checklist": False,
}


def clean(stored: Any, agents: list[str]) -> dict[str, Any]:
    """Saved settings with defaults for what's missing; `agents` are the ones Sensor knows."""
    raw = stored if isinstance(stored, dict) else {}
    settings = {**DEFAULTS, **raw}
    if "min_severity" not in raw and "show_low" in raw:
        settings["min_severity"] = "low" if raw["show_low"] else "medium"
    if settings["min_severity"] not in MIN_SEVERITIES:
        settings["min_severity"] = "medium"
    settings.pop("show_low", None)
    settings["categories"] = [c for c in settings["categories"] if c in CATEGORIES]
    sources = settings["sources"] if isinstance(settings["sources"], list) else agents
    settings["sources"] = [s for s in sources if s in agents]
    settings.pop("wake_sources", None)
    return settings
