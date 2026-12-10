"""A server on the OpenAI protocol at an address the user gives, local or not: LM Studio, vLLM,
llama.cpp and the like. No key, and no model list: Settings takes the address and a model id."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .base import Provider
from .openai import protocol_kwargs
from .reasoning import openai_efforts

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway


class Compatible(Provider):
    id = "openai-compatible"
    name = "OpenAI-compatible server"

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        from langchain_openai import ChatOpenAI

        from .openai_chat import one_api

        # Never a key saved for another provider: the server could be anyone's.
        kwargs = protocol_kwargs(spec, self, "not-needed")
        if spec.base_url:
            kwargs["base_url"] = spec.base_url
        return one_api(ChatOpenAI(**kwargs))

    def default_efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        return openai_efforts(model)
