"""Anthropic's own API, for Claude models on the user's API key.

A key, not a sign-in: Anthropic does not let other apps offer a claude.ai login or spend a Claude
subscription, and blocks the ones that try. Max and Team plans come with monthly API credit for a
key, which covers some of the same ground.

The catalogue is the Models API, which needs the key, and describes each model's context window,
output limit and the effort levels it takes. Those decide what a request may send: an effort
level the model lacks is a 400.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from ..review import split_cache_prefix
from .base import MAX_RETRIES, CatalogueError, Provider
from .catalogue import LIST_TIMEOUT_SECONDS, ModelOption, as_listed

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

# Claude's `output_config.effort`. Thinking itself is adaptive and, on current models, cannot be
# turned off, so there is no "none".
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
# Anthropic caches a prompt up to where a request marks it: Sensor marks its static instructions
# and the shared evidence prefix (before `TASK_MARKER`), so Alignment, Bug, and Checklist calls on
# the same evidence reuse the cached KV prefix.
CACHE_POINT = {"type": "ephemeral"}


def mark_evidence_cache_point(messages: list[dict[str, Any]]) -> None:
    """Marks the shared evidence prefix before `TASK_MARKER` with Anthropic's cache breakpoint."""
    for message in messages:
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            split = split_cache_prefix(message["content"])
            if split and split[0]:
                prefix, suffix = split
                message["content"] = [
                    {"type": "text", "text": prefix, "cache_control": CACHE_POINT},
                    {"type": "text", "text": suffix},
                ]
            return


# A reply's ceiling when neither the spec nor the model list gives one.
MAX_OUTPUT_TOKENS = 64000
# Seconds before a request gives up: a model can think for minutes before it writes.
TIMEOUT_SECONDS = 300
# The most models one page of the Models API lists: every Claude model fits.
PAGE_SIZE = 100


def efforts(raw: dict[str, Any]) -> list[str] | None:
    """The effort levels a model takes. The Models API lists each with a `supported` leaf; a model
    without the control (Claude Haiku 4.5) says so at the top."""
    effort = (raw.get("capabilities") or {}).get("effort")
    if not isinstance(effort, dict):
        return None
    return [
        level for level in EFFORTS if effort.get("supported") and (effort.get(level) or {}).get("supported")
    ]


def parse_models(models: list[dict[str, Any]]) -> list[ModelOption]:
    options = []
    for raw in models:
        model_id = str(raw.get("id") or "").strip()
        if not model_id:
            continue
        options.append(
            ModelOption(
                id=model_id,
                name=str(raw.get("display_name") or model_id),
                description="",
                context_length=int(raw.get("max_input_tokens") or 0),
                # Every Claude model in the catalogue reads images.
                input_modalities=["text", "image"],
                output_modalities=["text"],
                supported_parameters=["tools"],
                pricing={},
                reasoning_efforts=efforts(raw),
                max_output_tokens=raw.get("max_tokens") or None,
            )
        )
    # The API lists newest first, which is also the most useful order for the picker.
    return options


@lru_cache(maxsize=1)
def _chat_anthropic_cls() -> type:
    from langchain_anthropic import ChatAnthropic

    class ChatAnthropicDirect(ChatAnthropic):
        """Anthropic's own API with explicit breakpoints on the static system and evidence prefix."""

        def _get_request_payload(
            self, input_: Any, *, stop: list[str] | None = None, **kwargs: Any
        ) -> dict[str, Any]:
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            if isinstance(payload.get("system"), str) and payload["system"]:
                payload["system"] = [
                    {"type": "text", "text": payload["system"], "cache_control": CACHE_POINT}
                ]
            if payload.get("messages"):
                mark_evidence_cache_point(payload["messages"])
            return payload

    return ChatAnthropicDirect


class Anthropic(Provider):
    id = "anthropic"
    name = "Anthropic"
    key = "anthropic_api_key"
    env = "ANTHROPIC_API_KEY"
    key_label = "an Anthropic API key"
    hosts = ("api.anthropic.com",)
    models_dev = ("anthropic",)

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        """Sensor's instructions and shared evidence prefix are cached (`cache_control` marks
        both), `temperature` is never sent, and a reply's ceiling is the model's own output limit
        unless one was set."""
        api_key = self.saved_key(gateway)
        known = self.known(spec, gateway)
        return _chat_anthropic_cls()(
            model=spec.model,
            api_key=api_key,
            max_tokens=spec.max_tokens or known.get("max_output_tokens") or MAX_OUTPUT_TOKENS,
            streaming=True,
            stream_usage=True,
            model_kwargs={"cache_control": CACHE_POINT},
            default_request_timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
            **self.reasoning_kwargs(spec.reasoning_effort),
        )

    async def list_models(self, key: str | None) -> list[dict[str, Any]]:
        """Every model the key can use."""
        if not key:
            raise CatalogueError(409, "Connect an Anthropic API key to list Claude models")
        from anthropic import APIError, APIStatusError, AsyncAnthropic

        try:
            # One retry: Settings waits on the list.
            async with AsyncAnthropic(api_key=key, max_retries=1, timeout=LIST_TIMEOUT_SECONDS) as client:
                raw = [model.model_dump(mode="json") async for model in client.models.list(limit=PAGE_SIZE)]
        except APIStatusError as error:
            if error.status_code in {401, 403}:
                raise CatalogueError(401, "Anthropic rejected this API key") from error
            raise CatalogueError(502, "Could not reach Anthropic") from error
        except APIError as error:
            raise CatalogueError(502, "Could not reach Anthropic") from error
        return as_listed(parse_models(raw))

    async def check_key(self, key: str) -> None:
        await self.list_models(key)

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return {"output_config": {"effort": effort}} if effort in EFFORTS else {}
