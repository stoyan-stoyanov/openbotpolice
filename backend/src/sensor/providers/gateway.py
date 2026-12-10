"""The review model a spec names, built by its provider with what Sensor keeps: API keys, the
ChatGPT sign-in, the Ollama server and what each provider's model list said."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from ..model_spec import ModelSpec
from . import PROVIDERS
from .api_keys import KeyStore
from .chatgpt import SignIn


class ReviewChat(Protocol):
    """A chat model as a review uses it: sent the messages, with per-call settings."""

    async def ainvoke(self, messages: Any, /, **kwargs: Any) -> BaseMessage: ...


class ReviewModels(Protocol):
    """What the engine asks of the models it reviews with: the `ModelGateway`, or a stand-in (the
    fixture's, a test's)."""

    def chat_model(self, spec: ModelSpec) -> ReviewChat: ...

    def reasoning_options(self, spec: ModelSpec) -> list[str] | None: ...

    def validate_reasoning(self, spec: ModelSpec) -> None: ...


class ModelGateway:
    def __init__(
        self,
        keys: KeyStore,
        *,
        chatgpt: SignIn | None = None,
        ollama: Callable[[], dict[str, Any]] | None = None,
        catalogues: Callable[[], dict[str, Any]] | None = None,
    ):
        """`chatgpt` is the sign-in, when there is one; `ollama` reads the connected server and its
        models; `catalogues` reads what each provider's model list said, by provider and model."""
        self.keys = keys
        self.chatgpt = chatgpt
        self.ollama = ollama or (lambda: {})
        self.catalogues = catalogues or (lambda: {})

    def chat_model(self, spec: ModelSpec) -> BaseChatModel:
        self.validate_reasoning(spec)
        return PROVIDERS[spec.provider].chat_model(spec, self)

    def reasoning_options(self, spec: ModelSpec) -> list[str] | None:
        """The efforts the model takes: None when not known, [] when it has no control."""
        provider = PROVIDERS[spec.provider]
        return provider.efforts(spec.model, provider.known(spec, self))

    def validate_reasoning(self, spec: ModelSpec) -> None:
        provider = PROVIDERS[spec.provider]
        provider.validate_effort(spec.model, spec.reasoning_effort, provider.known(spec, self))
