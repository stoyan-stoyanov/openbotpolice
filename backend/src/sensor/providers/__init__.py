"""The model providers Sensor reviews with, by the id settings keep.

Adding one: a `base.Provider` subclass in a module of its own, listed here, with its id in
`model_spec.ProviderId` and its key, if it takes one, in `schemas.SavedSecrets`.
`tests/test_gateway.py` checks the three agree and builds every provider's model.
"""

from __future__ import annotations

from .anthropic import Anthropic
from .base import CatalogueError, Provider
from .chatgpt import ChatGPT
from .compatible import Compatible
from .errors import describe_failure, error_host
from .gemini import Gemini
from .ollama import Ollama
from .openai import OpenAI
from .openrouter import OpenRouter
from .vercel import Vercel

PROVIDERS: dict[str, Provider] = {
    provider.id: provider
    for provider in (
        OpenAI(),
        OpenRouter(),
        Vercel(),
        Compatible(),
        ChatGPT(),
        Ollama(),
        Anthropic(),
        Gemini(),
    )
}


def describe_provider_error(error: BaseException) -> str:
    """A sentence a person can act on, instead of a provider's nested JSON: the provider's own
    words when the failure is one only it has, else the words for any provider's, naming the one
    the failed request went to."""
    for provider in PROVIDERS.values():
        if said := provider.describe_error(error):
            return said
    host = error_host(error)
    named = next((p.name for p in PROVIDERS.values() if host and host in p.hosts), "The selected provider")
    return describe_failure(error, named)


__all__ = ["PROVIDERS", "CatalogueError", "Provider", "describe_provider_error"]
