"""Ollama, on a server the user runs, local or not: its native API, with no key."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from .base import Provider

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

DEFAULT_URL = "http://127.0.0.1:11434"
# The context a model gets unless the user sets another: Ollama's own default is a few thousand
# tokens, less than a review's prompt.
DEFAULT_NUM_CTX = 32768
# Seconds before a request gives up: a local model can take minutes to load and answer.
TIMEOUT_SECONDS = 300
# Seconds for each of the server's answers while its models are listed.
LIST_TIMEOUT_SECONDS = 10
# Models described at once while listing, so a long list doesn't swamp the server.
DESCRIBED_AT_ONCE = 4


def ollama_model(config: dict[str, Any], model: str, base_url: str | None = None) -> dict[str, Any]:
    """What the connected server said about a model; nothing when the spec names another server."""
    if base_url and base_url != config.get("base_url"):
        return {}
    return next((item for item in config.get("models", []) if item.get("id") == model), {})


def context_window(config: dict[str, Any], known: dict[str, Any]) -> int:
    """The context the user chose, capped at what the model takes."""
    requested = config.get("num_ctx", DEFAULT_NUM_CTX)
    return min(requested, known["context_length"]) if known.get("context_length") else requested


class OllamaConnection(BaseModel):
    base_url: str = DEFAULT_URL
    num_ctx: int = Field(default=DEFAULT_NUM_CTX, ge=1)

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path
        ):
            raise ValueError(
                "Use an Ollama server address such as http://127.0.0.1:11434, without /api or /v1"
            )
        try:
            _ = parsed.port
        except ValueError as error:
            raise ValueError("The server address has an invalid port") from error
        return value


async def discover_models(base_url: str) -> list[dict[str, Any]]:
    """The server's models, each with what it can do and the context it takes."""
    # Avoid environment proxies for the user's local server; remote addresses still work directly.
    async with httpx.AsyncClient(base_url=base_url, timeout=LIST_TIMEOUT_SECONDS, trust_env=False) as client:
        response = await client.get("/api/tags")
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise ValueError("The server did not return an Ollama model list")
        limit = asyncio.Semaphore(DESCRIBED_AT_ONCE)

        async def describe(item: dict[str, Any]) -> dict[str, Any]:
            name = item.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError("The server returned a model without a name")
            async with limit:
                details = await client.post("/api/show", json={"model": name})
                details.raise_for_status()
            info = details.json()
            capabilities = info.get("capabilities", [])
            if not isinstance(capabilities, list):
                capabilities = []
            context = max(
                (
                    v
                    for k, v in info.get("model_info", {}).items()
                    if k.endswith(".context_length") and isinstance(v, int)
                ),
                default=0,
            )
            return {
                "id": name,
                "name": name,
                "capabilities": capabilities,
                "context_length": context,
                "size": item.get("size", 0),
                "description": f"Ollama · {name}",
            }

        return sorted(
            await asyncio.gather(*(describe(item) for item in payload["models"])),
            key=lambda item: item["name"],
        )


class Ollama(Provider):
    id = "ollama"
    name = "Ollama"
    switches_reasoning = True

    def known(self, spec: ModelSpec, gateway: ModelGateway) -> dict[str, Any]:
        return ollama_model(gateway.ollama(), spec.model, spec.base_url)

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        from langchain_ollama import ChatOllama

        config = gateway.ollama()
        known = ollama_model(config, spec.model, spec.base_url)
        # A model that thinks does so unless an effort says otherwise.
        thinks = True if "thinking" in known.get("capabilities", []) else None
        return ChatOllama(
            model=spec.model,
            base_url=spec.base_url or config.get("base_url") or DEFAULT_URL,
            temperature=spec.temperature,
            num_predict=spec.max_tokens,
            num_ctx=context_window(config, known),
            reasoning=self.reasoning_kwargs(spec.reasoning_effort).get("reasoning", thinks),
            client_kwargs={"timeout": TIMEOUT_SECONDS, "trust_env": False},
        )

    def default_efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        if model.rsplit("/", 1)[-1].startswith("gpt-oss"):
            return ["low", "medium", "high"]
        if "capabilities" in known:
            return ["none", "enabled"] if "thinking" in known["capabilities"] else []
        return None

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return {"reasoning": False if effort == "none" else True if effort == "enabled" else effort}

    def describe_error(self, error: BaseException) -> str:
        from ollama import ResponseError

        if isinstance(error, ResponseError):
            if error.status_code == 404:
                return "This model is not installed in Ollama. Download it in Ollama, then refresh it in Settings › Model."
            return f"Ollama could not run this model: {error.error}"
        if isinstance(error, ConnectionError) and "Ollama" in str(error):
            return (
                "Could not connect to Ollama. Start Ollama and check its server address in Settings › Model."
            )
        return ""
