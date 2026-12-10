"""Sensor's settings: what it reviews, with which model, and when. Kept in the database under `KEY`;
`PUT /api/settings` checks a change (`schemas.SettingsUpdate`), and the engine applies it."""

from __future__ import annotations

from typing import Any

from .review import CATEGORIES, DEFAULT_CATEGORIES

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
    # Low-severity findings are kept either way; off, they don't show, count or notify.
    "show_low": False,
    # New medium and high findings go to the agent while it works, through its hooks. Only
    # `PUT /api/steer` changes it, as it adds or removes the hooks.
    "steer": False,
    # A second look for bugs while the agent works: what its change meets in the project, each
    # checked on its own (`checklist.py`). Several calls for each of a turn's changes.
    "checklist": False,
}


def clean(stored: Any, agents: list[str]) -> dict[str, Any]:
    """Saved settings with defaults for what's missing; `agents` are the ones Sensor knows."""
    settings = {**DEFAULTS, **(stored if isinstance(stored, dict) else {})}
    settings["categories"] = [c for c in settings["categories"] if c in CATEGORIES]
    sources = settings["sources"] if isinstance(settings["sources"], list) else agents
    settings["sources"] = [s for s in sources if s in agents]
    return settings
