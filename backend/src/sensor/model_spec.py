"""The model a review uses, as settings keep it: which provider, which model, and how."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# How settings and the API name each provider; stored, so an id never changes. "codex" is the
# ChatGPT sign-in, which reaches the backend the Codex CLI uses; it isn't the Codex agent.
ProviderId = Literal[
    "openai", "openrouter", "vercel", "openai-compatible", "codex", "ollama", "anthropic", "gemini"
]
# A reasoning level, or "enabled" and "none" for a model whose thinking is a switch.
ReasoningEffort = Literal["none", "enabled", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]


class ModelSpec(BaseModel):
    provider: ProviderId
    model: str = Field(min_length=1)
    base_url: str | None = None
    temperature: float = Field(default=0.1, ge=0, le=2)
    # None, and nothing is sent: the model's own maximum applies. A cap here only ever truncates
    # a reply — the model stops when it is done — and a reasoning model can spend the whole
    # allowance thinking and stop before writing a character, which is exactly what happened.
    # Kept as a field so a deliberate ceiling is still possible; it is simply not the default.
    max_tokens: int | None = Field(default=None, ge=1)
    reasoning_effort: ReasoningEffort | None = Field(
        default=None,
        description="Provider default when omitted. Use a supported effort level, or enabled/none for a model with a thinking toggle.",
    )
