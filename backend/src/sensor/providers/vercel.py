"""Vercel's AI Gateway, as a second way to reach the same models.

OpenRouter routes through a shared pool, and when that pool is busy every model behind it is
busy at once — which is how `openai/gpt-5.6-luna` came to fail nine runs in an evening with
nothing wrong on this machine. A second gateway to the same model is the answer to that, not a
different model.

The API is OpenAI-compatible and the model ids are provider-prefixed in the same shape
(`openai/gpt-5.6-luna`), so a spec moves between the two by changing its provider and nothing
else. The model list is public — no key needed to browse — which means the picker can show what
is available before anyone has pasted anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx

from .base import CatalogueError, Provider
from .catalogue import LIST_TIMEOUT_SECONDS, ModelOption, as_listed, by_name, pricing
from .openai import protocol_kwargs
from .reasoning import GATEWAY_EFFORTS, gateway_reasoning, ordered

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

HOST = "ai-gateway.vercel.sh"
BASE_URL = f"https://{HOST}/v1"


def efforts(raw: dict[str, Any]) -> list[str] | None:
    """The efforts a model takes, from the gateway's reasoning controls: None when it lists none."""
    controls = raw.get("reasoning_options")
    if not isinstance(controls, list):
        return None
    values: list[str] = []
    for control in controls:
        if control.get("type") == "effort":
            values.extend(value for value in control.get("values", []) if value in GATEWAY_EFFORTS)
        elif control.get("type") == "toggle":
            values.extend(["none", "enabled"])
    return ordered(values)


def parse_models(payload: dict[str, Any]) -> list[ModelOption]:
    options: list[ModelOption] = []
    for raw in payload.get("data", []):
        model_id = str(raw.get("id") or "").strip()
        # `type` separates language models from embedding and image ones, which can't review.
        if not model_id or str(raw.get("type") or "language") != "language":
            continue
        # The gateway does not publish a per-model parameter list the way OpenRouter does.
        # It is OpenAI-compatible throughout, so the parameters the app relies on are the
        # ones the OpenAI API defines, and the picker's filter has nothing to filter on.
        options.append(
            ModelOption(
                id=model_id,
                name=str(raw.get("name") or model_id),
                description=str(raw.get("description") or ""),
                context_length=int(raw.get("context_window") or 0),
                input_modalities=["text"],
                output_modalities=["text"],
                supported_parameters=["tools"],
                pricing=pricing(raw),
                reasoning_efforts=efforts(raw),
            )
        )
    return by_name(options)


class Vercel(Provider):
    id = "vercel"
    name = "Vercel AI Gateway"
    key = "vercel_api_key"
    # Vercel's own name for it, so an existing shell environment is picked up unchanged.
    env = "AI_GATEWAY_API_KEY"
    key_label = "a Vercel AI Gateway API key"
    hosts = (HOST,)
    models_dev = ("vercel",)
    switches_reasoning = True

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        from .openai_chat import ChatVercel

        return ChatVercel(**protocol_kwargs(spec, self, self.saved_key(gateway)), base_url=BASE_URL)

    async def list_models(self, key: str | None) -> list[dict[str, Any]]:
        """Every language model the gateway offers.

        The key is sent when there is one and the call works without it: the catalogue is public,
        and being able to see the models before connecting is the difference between "add a key
        and hope" and "add a key to use this one".
        """
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            async with httpx.AsyncClient(timeout=LIST_TIMEOUT_SECONDS) as client:
                response = await client.get(f"{BASE_URL}/models", headers=headers)
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise CatalogueError(409, "The Vercel AI Gateway key was rejected.") from error
            raise CatalogueError(502, "The Vercel AI Gateway is unreachable.") from error
        except httpx.HTTPError as error:
            raise CatalogueError(502, "The Vercel AI Gateway is unreachable.") from error
        return as_listed(parse_models(response.json()))

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return gateway_reasoning(effort)
