"""The coding agents Sensor watches, in the order the app lists them. Adding one: docs/agent-adapters.md."""

from __future__ import annotations

from functools import lru_cache

from ..folders import git_repository
from .base import Agent
from .claude import ClaudeCode
from .codex import Codex

AGENTS: dict[str, type[Agent]] = {agent.id: agent for agent in (ClaudeCode, Codex)}


@lru_cache(maxsize=1024)
def repository(folder: str) -> str:
    """The repository a session's folder belongs to: as git says, else as the agent that made the
    folder, a worktree that's gone, knows it (`Agent.repository_of`); else the folder itself."""
    if main := git_repository(folder):
        return main
    for agent in AGENTS.values():
        if main := agent.repository_of(folder):
            return main
    return folder


__all__ = ["AGENTS", "Agent", "repository"]
