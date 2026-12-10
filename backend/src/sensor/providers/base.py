"""What Sensor needs to know about a model provider to review with it.

One subclass per provider, one instance of each in `PROVIDERS`. A provider says how it's named and
reached, builds the chat model a review sends to, lists its models, says which reasoning efforts a
model takes and how a request asks for one, and puts its own failures into words. Anything it
leaves out has a plain default: no key, no model list, no reasoning control, the general words.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from .reasoning import EFFORTS

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

# Retries after a failed call, in the provider's client. A review that still fails is tried again
# on the session's next activity.
MAX_RETRIES = 2


class CatalogueError(Exception):
    """A model list, or a key check, that failed: the HTTP status and the words the API answers."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Provider:
    # How settings and the API name it, stored and so never changed, and how people do.
    id: ClassVar[str]
    name: ClassVar[str]
    # Its API key as the key file and the API name it, the variable in the environment that sets
    # it instead, and how a sentence asks for one ("an OpenAI API key"). None without a key.
    key: ClassVar[str | None] = None
    env: ClassVar[str | None] = None
    key_label: ClassVar[str] = ""
    # The hosts its requests go to: a failed request is put in its name.
    hosts: ClassVar[tuple[str, ...]] = ()
    # Its providers on models.dev, which date its models for the pickers.
    models_dev: ClassVar[tuple[str, ...]] = ()
    # Whether a model's thinking can be switched on and off ("enabled", "none"), not only set.
    switches_reasoning: ClassVar[bool] = False

    # Building ------------------------------------------------------------------------------

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        """The LangChain model a review sends to. Raises RuntimeError when it can't be reached:
        no key, or not signed in."""
        raise NotImplementedError

    def known(self, spec: ModelSpec, gateway: ModelGateway) -> dict[str, Any]:
        """What its model list said about the spec's model, as Sensor remembered it."""
        return gateway.catalogues().get(self.id, {}).get(spec.model, {})

    def saved_key(self, gateway: ModelGateway) -> str:
        """Its API key, or a RuntimeError asking for one."""
        if self.key and (key := gateway.keys.get(self.key)):
            return key
        raise RuntimeError(f"Connect {self.key_label} before using this model")

    # Its models ----------------------------------------------------------------------------

    async def list_models(self, key: str | None) -> list[dict[str, Any]]:
        """Its models as the pickers show them, with what building a request for each reads.
        Raises CatalogueError."""
        raise NotImplementedError

    async def check_key(self, key: str) -> None:
        """Raises CatalogueError when the provider turns the key down. A key it can't check is
        kept as given."""

    # Reasoning -----------------------------------------------------------------------------

    def default_efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        """The efforts of a model its list didn't describe (`reasoning_efforts` in `known`), by
        its family or what else is known: None when not known."""
        return None

    def efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        """The efforts a model takes: as its list said, else as its family does."""
        if isinstance(known.get("reasoning_efforts"), list):
            return known["reasoning_efforts"]
        return self.default_efforts(model, known)

    def validate_effort(self, model: str, effort: str | None, known: dict[str, Any]) -> None:
        """Raises ValueError for an effort the model doesn't take."""
        if effort is None:
            return
        allowed = self.efforts(model, known)
        if effort not in EFFORTS or (allowed is not None and effort not in allowed):
            options = ", ".join(allowed or []) or "provider default"
            raise ValueError(f"{model} does not support reasoning setting {effort!r}. Choose {options}.")
        if effort == "enabled" and not self.switches_reasoning:
            raise ValueError("This provider needs a reasoning effort level rather than an on/off setting.")

    def reasoning_kwargs(self, effort: str | None) -> dict[str, Any]:
        """What a request sends for a chosen effort; nothing for the model's own default."""
        return {} if effort is None else self.effort_kwargs(effort)

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return {"reasoning_effort": effort}

    # Failures ------------------------------------------------------------------------------

    def describe_error(self, error: BaseException) -> str:
        """Its own words for a failure only it has, or "" for the general ones."""
        return ""
