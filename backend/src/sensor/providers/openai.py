"""OpenAI's own API on the user's key, and the request every provider on the OpenAI protocol builds.

OpenAI's models aren't listed: Settings takes a model id.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .base import MAX_RETRIES, Provider
from .reasoning import openai_efforts

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

# Seconds before a request on the OpenAI protocol gives up; its client then tries it again.
TIMEOUT_SECONDS = 60


def protocol_kwargs(spec: ModelSpec, provider: Provider, api_key: str) -> dict[str, Any]:
    """What a chat model on the OpenAI protocol is built with, whichever provider serves it."""
    kwargs: dict[str, Any] = {
        "model": spec.model,
        "api_key": api_key,
        "temperature": spec.temperature,
        "timeout": TIMEOUT_SECONDS,
        "max_retries": MAX_RETRIES,
        # LangChain asks a stream for its usage only when it talks to OpenAI itself, so a run on a
        # gateway or a compatible server recorded no tokens.
        "stream_usage": True,
        **provider.reasoning_kwargs(spec.reasoning_effort),
    }
    if spec.reasoning_effort and spec.reasoning_effort != "none":
        # Some reasoning endpoints reject temperature when thinking is enabled.
        del kwargs["temperature"]
    if spec.max_tokens is not None:
        kwargs["max_tokens"] = spec.max_tokens
    return kwargs


class OpenAI(Provider):
    id = "openai"
    name = "OpenAI"
    key = "openai_api_key"
    env = "OPENAI_API_KEY"
    key_label = "an OpenAI API key"
    hosts = ("api.openai.com",)
    models_dev = ("openai",)

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        from .openai_chat import ChatOpenAIDirect, one_api

        return one_api(ChatOpenAIDirect(**protocol_kwargs(spec, self, self.saved_key(gateway))))

    def default_efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        return openai_efforts(model)
