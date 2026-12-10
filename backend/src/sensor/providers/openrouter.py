"""OpenRouter: models from many providers on one key, on the OpenAI protocol."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx

from .base import CatalogueError, Provider
from .catalogue import LIST_TIMEOUT_SECONDS, ModelOption, as_listed, by_name, pricing
from .errors import error_host, metadata, status_code
from .openai import protocol_kwargs
from .reasoning import GATEWAY_EFFORTS, gateway_reasoning, ordered

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

HOST = "openrouter.ai"
BASE_URL = f"https://{HOST}/api/v1"
# How Sensor names itself to OpenRouter, which also reports each call's cost with metadata on.
HEADERS = {"X-OpenRouter-Title": "Open Bot Police", "X-OpenRouter-Metadata": "enabled"}


def efforts(raw: dict[str, Any]) -> list[str] | None:
    """The efforts a model takes, as OpenRouter lists them: None when it doesn't say."""
    reasoning = raw.get("reasoning")
    if not isinstance(reasoning, dict):
        return None if "reasoning" in raw.get("supported_parameters", []) else []
    if "supported_efforts" not in reasoning:
        return []
    values = reasoning["supported_efforts"]
    values = GATEWAY_EFFORTS if values is None else values
    if reasoning.get("mandatory"):
        values = [value for value in values if value != "none"]
    return ordered(values)


def parse_models(payload: dict[str, Any]) -> list[ModelOption]:
    options: list[ModelOption] = []
    for raw in payload.get("data", []):
        model_id = str(raw.get("id") or "").strip()
        if not model_id:
            continue
        supported = [str(value) for value in raw.get("supported_parameters") or []]
        # A coding task calls tools on every step; a model that cannot is no use here.
        if "tools" not in supported:
            continue
        architecture = raw.get("architecture") or {}
        output_modalities = [str(value) for value in architecture.get("output_modalities") or []]
        if output_modalities and "text" not in output_modalities:
            continue
        options.append(
            ModelOption(
                id=model_id,
                name=str(raw.get("name") or model_id),
                description=str(raw.get("description") or ""),
                context_length=int(raw.get("context_length") or 0),
                input_modalities=[str(value) for value in architecture.get("input_modalities") or []],
                output_modalities=output_modalities,
                supported_parameters=supported,
                pricing=pricing(raw),
                reasoning_efforts=efforts(raw),
            )
        )
    return by_name(options)


class OpenRouter(Provider):
    id = "openrouter"
    name = "OpenRouter"
    key = "openrouter_api_key"
    env = "OPENROUTER_API_KEY"
    key_label = "an OpenRouter API key"
    hosts = (HOST,)
    models_dev = ("openrouter",)
    switches_reasoning = True

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        from .openai_chat import ChatOpenRouter

        kwargs = protocol_kwargs(spec, self, self.saved_key(gateway))
        return ChatOpenRouter(**kwargs, base_url=BASE_URL, default_headers=HEADERS)

    async def list_models(self, key: str | None) -> list[dict[str, Any]]:
        if not key:
            raise CatalogueError(409, "Add an OpenRouter API key in Settings › Model to load models")
        return await self._models(key, "OpenRouter could not return the available models")

    async def check_key(self, key: str) -> None:
        await self._models(key, "OpenRouter could not check this API key")

    async def _models(self, key: str, failed: str) -> list[dict[str, Any]]:
        """The models this key can use; `failed` says so when OpenRouter answers with an error."""
        try:
            async with httpx.AsyncClient(timeout=LIST_TIMEOUT_SECONDS) as client:
                response = await client.get(
                    f"{BASE_URL}/models/user",
                    headers={"Authorization": f"Bearer {key}", "X-OpenRouter-Title": "Open Bot Police"},
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise CatalogueError(401, "OpenRouter rejected this API key") from error
            raise CatalogueError(502, failed) from error
        except httpx.HTTPError as error:
            raise CatalogueError(502, "Could not connect to OpenRouter") from error
        return as_listed(parse_models(response.json()))

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return gateway_reasoning(effort)

    def describe_error(self, error: BaseException) -> str:
        if status_code(error) != 429:
            return ""
        upstream = metadata(error)
        if upstream.get("limit_source") == "upstream_provider_shared_pool":
            attempted = upstream.get("provider_name") or "every available provider"
            return (
                f"This model is temporarily rate-limited upstream ({attempted}). Every provider "
                "for it is busy right now — wait a moment and try again, pick another model in "
                "Settings, or add your own provider key on OpenRouter."
            )
        if error_host(error) == HOST:
            return (
                "Your OpenRouter account has hit its rate limit. Wait for it to reset, or add credit "
                "or your own provider key on OpenRouter."
            )
        return ""
