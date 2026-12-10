"""Google's Gemini API, for Gemini models on the user's API key.

A key, not a sign-in: Google's terms forbid other apps from using the Gemini CLI's or
Antigravity's Google login, and suspends accounts that do. A Google AI Pro or Ultra plan helps
only through the Cloud credits it adds to the user's own key.

The catalogue is the Models API, which needs the key. It gives each model's context window and
output limit and whether it thinks, but not which thinking levels it takes; those come from the
model profiles LangChain ships, and a model newer than them is left to its own default.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import httpx2

from .base import MAX_RETRIES, CatalogueError, Provider
from .catalogue import LIST_TIMEOUT_SECONDS, ModelOption, as_listed, by_name

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ..model_spec import ModelSpec
    from .gateway import ModelGateway

# Gemini's `thinking_level`. Which of them a model takes varies, and the Models API does not say.
EFFORTS = ["minimal", "low", "medium", "high"]
# Models that `generateContent` lists but can't review text: speech, image generation,
# embeddings and the live audio models.
UNSUITED = ("-tts", "-image", "embedding", "-live", "-audio", "-translate")
# Seconds before a request gives up: a model can think for minutes before it writes.
TIMEOUT_SECONDS = 300
# The most models one page lists: every Gemini model fits.
PAGE_SIZE = 1000


def parse_models(models: list[dict[str, Any]]) -> list[ModelOption]:
    # A private module of langchain-google-genai, which is why pyproject.toml pins it to a minor.
    from langchain_google_genai.data._profiles import _PROFILES

    options = []
    for raw in models:
        model_id = str(raw.get("name") or "").removeprefix("models/")
        if (
            not model_id.startswith("gemini-")
            or any(part in model_id for part in UNSUITED)
            or "generateContent" not in (raw.get("supported_actions") or [])
        ):
            continue
        profile = _PROFILES.get(model_id) or {}
        if profile.get("tool_calling") is False:
            continue
        if raw.get("thinking") is False:
            efforts: list[str] | None = []
        else:
            levels = profile.get("reasoning_effort_levels")
            efforts = [level for level in EFFORTS if level in levels] if levels else None
        options.append(
            ModelOption(
                id=model_id,
                name=str(raw.get("display_name") or model_id),
                description=str(raw.get("description") or ""),
                context_length=int(raw.get("input_token_limit") or 0),
                input_modalities=["text", "image"],
                output_modalities=["text"],
                supported_parameters=["tools"],
                pricing={},
                reasoning_efforts=efforts,
                max_output_tokens=raw.get("output_token_limit") or None,
            )
        )
    return by_name(options)


class Gemini(Provider):
    id = "gemini"
    name = "Google Gemini"
    key = "gemini_api_key"
    env = "GEMINI_API_KEY"
    key_label = "a Gemini API key"
    hosts = ("generativelanguage.googleapis.com",)
    models_dev = ("google",)

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        """Gemini on Google's native `generateContent` API. No temperature: Google advises against
        one for its thinking models. Google caches a repeated prefix on its own."""
        api_key = self.saved_key(gateway)
        from langchain_google_genai import ChatGoogleGenerativeAI

        known = self.known(spec, gateway)
        return ChatGoogleGenerativeAI(
            model=spec.model,
            api_key=api_key,
            temperature=None,
            max_output_tokens=spec.max_tokens or known.get("max_output_tokens"),
            streaming=True,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
            **self.reasoning_kwargs(spec.reasoning_effort),
        )

    async def list_models(self, key: str | None) -> list[dict[str, Any]]:
        """Every Gemini model the key can use for text."""
        if not key:
            raise CatalogueError(409, "Connect a Gemini API key to list Gemini models")
        from google import genai
        from google.genai import types
        from google.genai.errors import APIError

        # Google takes the timeout in milliseconds.
        client = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=LIST_TIMEOUT_SECONDS * 1000)
        )
        try:
            async with client.aio as aclient:
                pages = await aclient.models.list(config={"page_size": PAGE_SIZE})
                raw = [model.model_dump(mode="json") async for model in pages]
        except APIError as error:
            # Google answers a bad key with 400 API_KEY_INVALID, not 401.
            if error.code in {401, 403} or "API_KEY_INVALID" in str(error):
                raise CatalogueError(401, "Google rejected this Gemini API key") from error
            raise CatalogueError(502, "Could not reach the Gemini API") from error
        # Google's SDK sends with httpx2, so a network failure is one of its errors.
        except (httpx.HTTPError, httpx2.HTTPError) as error:
            raise CatalogueError(502, "Could not reach the Gemini API") from error
        return as_listed(parse_models(raw))

    async def check_key(self, key: str) -> None:
        await self.list_models(key)

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return {"thinking_level": effort} if effort in EFFORTS else {}
