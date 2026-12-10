"""Reasoning efforts: every level Sensor knows, and what the providers on one protocol share. Which
efforts a model takes, and how a request asks for one, is each provider's (`Provider.efforts`)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, get_args

from ..model_spec import ReasoningEffort

EFFORTS: list[str] = list(get_args(ReasoningEffort))
# What OpenRouter's and Vercel's reasoning extension takes as a level.
GATEWAY_EFFORTS = [value for value in EFFORTS if value not in {"enabled", "ultra"}]
# OpenAI's older families, which take no effort at all.
NO_EFFORTS = re.compile(r"^(gpt-[34]|o1-(mini|preview))")


def ordered(values: Iterable[Any]) -> list[str]:
    """The efforts among `values` that Sensor knows, in its order."""
    given = list(values)
    return [value for value in EFFORTS if value in given]


def openai_efforts(model: str) -> list[str] | None:
    """An OpenAI model's efforts by its family: none for the older ones, else not known."""
    return [] if NO_EFFORTS.match(model) else None


def gateway_reasoning(effort: str) -> dict[str, Any]:
    """An effort in OpenRouter's and Vercel's reasoning extension: a switch, or a level."""
    value = {"enabled": effort == "enabled"} if effort in {"none", "enabled"} else {"effort": effort}
    return {"extra_body": {"reasoning": value}}
