"""What the providers' model lists share: one option per model, as the pickers show it."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, Field

# Seconds a provider has to list its models; Settings waits on it.
LIST_TIMEOUT_SECONDS = 30


class ModelOption(BaseModel):
    """A model as the pickers show it, and what building a request for it reads."""

    id: str
    name: str
    description: str = ""
    # Input tokens it takes, 0 when the provider doesn't say.
    context_length: int = 0
    input_modalities: list[str] = Field(default_factory=list)
    output_modalities: list[str] = Field(default_factory=list)
    supported_parameters: list[str] = Field(default_factory=list)
    pricing: dict[str, str] = Field(default_factory=dict)
    # None when the provider doesn't say, [] when the model has no control.
    reasoning_efforts: list[str] | None = None
    max_output_tokens: int | None = None


def pricing(raw: dict[str, Any]) -> dict[str, str]:
    """A model's prices as text, leaving out the ones the provider left empty."""
    return {str(key): str(value) for key, value in (raw.get("pricing") or {}).items() if value is not None}


def by_name(options: Iterable[ModelOption]) -> list[ModelOption]:
    return sorted(options, key=lambda option: (option.name.casefold(), option.id))


def as_listed(options: Iterable[ModelOption]) -> list[dict[str, Any]]:
    """The options as the API answers and Sensor remembers them: only what the provider gave, so a
    field one provider never fills isn't written for its models."""
    return [option.model_dump(mode="json", exclude_unset=True) for option in options]
