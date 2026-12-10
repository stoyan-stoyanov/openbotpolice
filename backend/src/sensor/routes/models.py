"""The model Sensor reviews with: connections and API keys, each provider's models, the ChatGPT
sign-in, and checking a model before a review needs it."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from langchain_core.messages import HumanMessage

from .. import schemas as api
from ..model_spec import ModelSpec
from ..providers import PROVIDERS, CatalogueError, Provider, chatgpt, describe_provider_error
from ..providers.api_keys import ENV_KEYS
from ..providers.ollama import OllamaConnection, discover_models
from ..services import Services
from .common import ServicesDep, authorize

router = APIRouter(dependencies=[Depends(authorize)])

# Seconds the check waits for its one word: a reasoning model can think a while even over that.
CHECK_SECONDS = 90
# Seconds to list an Ollama server's models: it's asked about each one, a few at a time.
OLLAMA_LIST_SECONDS = 40


async def listed(services: Services, provider_id: str) -> dict[str, Any]:
    """A provider's models: listed with its saved key, remembered for building requests, and
    dated for the picker."""
    provider = PROVIDERS[provider_id]
    try:
        models = await provider.list_models(services.keys.get(provider.key) if provider.key else None)
    except CatalogueError as error:
        raise HTTPException(error.status, str(error)) from error
    except RuntimeError as error:  # The key file couldn't be read.
        raise HTTPException(409, str(error)) from error
    services.remember_catalogue(provider_id, models)
    return {"models": services.registry.dated(provider_id, models)}


def key_provider(secret_key: str) -> Provider:
    """The provider a key is for; a 404 for a key Sensor doesn't keep."""
    if provider := next((p for p in PROVIDERS.values() if p.key == secret_key), None):
        return provider
    raise HTTPException(404, "Unknown key")


@router.get("/api/connections", response_model=api.Connections)
async def connections(services: ServicesDep) -> dict[str, Any]:
    keys = list(ENV_KEYS)
    saved = await asyncio.gather(*(asyncio.to_thread(services.keys.get, key) for key in keys))
    codex_models = await chatgpt.list_models(services.codex)
    if codex_models:
        services.remember_catalogue("codex", codex_models)
    return {
        "secrets": {key: bool(value) for key, value in zip(keys, saved, strict=True)},
        "codex": services.codex.status(),
        "codex_models": services.registry.dated("codex", codex_models),
        "ollama": services.store.get_setting("ollama", None),
    }


@router.post("/api/models/reasoning-options", response_model=api.ReasoningOptions)
async def reasoning_options(payload: ModelSpec, services: ServicesDep) -> dict[str, Any]:
    return {"efforts": services.models.reasoning_options(payload)}


@router.post("/api/models/check", response_model=api.ModelCheck)
async def check_model(payload: ModelSpec, services: ServicesDep) -> dict[str, Any]:
    """Ask the model for a word, so a wrong key or model shows up before a review needs it."""
    try:
        chat = services.models.chat_model(payload)
        async with asyncio.timeout(CHECK_SECONDS):
            await chat.ainvoke([HumanMessage(content="Reply with the word ready.")])
    except Exception as error:  # noqa: BLE001 - any failure is the answer
        return {"ok": False, "error": describe_provider_error(error)}
    return {"ok": True, "error": None}


@router.put("/api/connections/ollama", response_model=api.OllamaConfig)
async def connect_ollama(payload: OllamaConnection, services: ServicesDep) -> dict[str, Any]:
    try:
        async with asyncio.timeout(OLLAMA_LIST_SECONDS):
            models = await discover_models(payload.base_url)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, TimeoutError) as error:
        raise HTTPException(
            status_code=502,
            detail="Could not read models from Ollama. Make sure Ollama is running and check the server address.",
        ) from error
    config = {**payload.model_dump(), "models": models, "connected": True}
    services.store.set_setting("ollama", config)
    return config


@router.get("/api/vercel/models", response_model=api.GatewayModels)
async def vercel_models(services: ServicesDep) -> dict[str, Any]:
    return await listed(services, "vercel")


@router.get("/api/anthropic/models", response_model=api.AnthropicModels)
async def anthropic_models(services: ServicesDep) -> dict[str, Any]:
    return await listed(services, "anthropic")


@router.get("/api/gemini/models", response_model=api.GeminiModels)
async def gemini_models(services: ServicesDep) -> dict[str, Any]:
    return await listed(services, "gemini")


@router.get("/api/openrouter/models", response_model=api.GatewayModels)
async def openrouter_models(services: ServicesDep) -> dict[str, Any]:
    return await listed(services, "openrouter")


@router.post("/api/codex/login", status_code=202, response_model=api.CodexLogin)
async def codex_login(services: ServicesDep) -> dict[str, Any]:
    try:
        url = await services.codex.begin_login()
    except chatgpt.SignInError as error:
        raise HTTPException(409, str(error)) from error
    return {"url": url, "status": services.codex.status()}


@router.post("/api/codex/login/cancel", status_code=204)
async def codex_cancel(services: ServicesDep) -> None:
    await services.codex.cancel_login()


@router.post("/api/codex/logout", status_code=204)
async def codex_logout(services: ServicesDep) -> None:
    await services.codex.cancel_login()
    try:
        services.codex.logout()
    except chatgpt.SignInError as error:
        raise HTTPException(503, str(error)) from error


@router.put("/api/connections/secrets/{secret_key}", status_code=204)
async def put_secret(secret_key: str, payload: api.SecretUpdate, services: ServicesDep) -> None:
    provider = key_provider(secret_key)
    # Checked against its provider before it's kept, where the provider can check one.
    try:
        await provider.check_key(payload.value)
    except CatalogueError as error:
        raise HTTPException(error.status, str(error)) from error
    try:
        await asyncio.to_thread(services.keys.set, secret_key, payload.value)
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


@router.delete("/api/connections/secrets/{secret_key}", status_code=204)
async def delete_secret(secret_key: str, services: ServicesDep) -> None:
    provider = key_provider(secret_key)
    if provider.env and os.getenv(provider.env):
        raise HTTPException(
            409,
            f"{provider.env} is set in the environment Open Bot Police was started from. Remove it there to disconnect.",
        )
    await asyncio.to_thread(services.keys.delete, secret_key)
