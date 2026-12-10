"""The models a ChatGPT subscription serves, asked of the account itself."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import httpx

from .transport import BASE_URL

if TYPE_CHECKING:
    from .signin import SignIn

logger = logging.getLogger(__name__)

# `GET /codex/models` answers with what this subscription actually serves — which is how the ids
# stopped being guesses: the first list here was read off two other clients and was wrong in both
# directions, naming `gpt-5.5-codex`, which the endpoint refuses outright, and missing the whole
# 5.6 family.
MODELS_URL = f"{BASE_URL}/models"
# The endpoint hides a model from a client too old to drive it, comparing against this. We are
# not the Codex CLI at any version, so pinning a number would mean silently losing new models
# the day OpenAI raises the bar. Asking as a version above every gate is the honest reading of
# a field that only decides what we are allowed to be told about.
CLIENT_VERSION = "99.0.0"
# Seconds for the list; Settings waits on it.
TIMEOUT_SECONDS = 20
# Only for when the catalogue cannot be reached — offline, or the endpoint moved. Deliberately
# short: a stale list that looks complete is worse than an obviously partial one, and Settings
# lets someone type any id.
FALLBACK_MODELS: list[dict[str, Any]] = [
    {"id": "gpt-5.5", "name": "GPT-5.5", "description": ""},
    {"id": "gpt-5.4", "name": "GPT-5.4", "description": ""},
]


# The efforts the Responses API takes. The catalogue also lists modes the Codex CLI implements
# itself, such as "ultra" (maximum reasoning plus its automatic delegation), and marks nothing to
# tell them apart; sent, those are refused.
EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]


def efforts(raw: dict[str, Any]) -> list[str] | None:
    """The efforts a model takes, as the catalogue lists them: None when it doesn't say."""
    levels = raw.get("supported_reasoning_levels")
    if not isinstance(levels, list):
        return None
    values = [level.get("effort") if isinstance(level, dict) else level for level in levels]
    return [value for value in EFFORTS if value in values]


def parse_models(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The models worth offering, from the catalogue's answer.

    `visibility` is the endpoint's own word for what belongs in a picker: it also returns
    internal entries (`codex-auto-review`, `gpt-reserve`) that exist to serve the Codex CLI's
    own machinery and are not models anyone should pick. `priority` is its preferred order.
    """
    models = payload.get("models")
    if not isinstance(models, list):
        return []
    listed = [
        model
        for model in models
        if isinstance(model, dict) and model.get("visibility") == "list" and model.get("slug")
    ]
    listed.sort(key=lambda model: model.get("priority") or 999)
    return [
        {
            "id": str(model["slug"]),
            "name": str(model.get("display_name") or model["slug"]),
            "description": str(model.get("description") or ""),
            "reasoning_efforts": efforts(model),
        }
        for model in listed
    ]


async def list_models(sign_in: SignIn) -> list[dict[str, Any]]:
    """What this subscription serves; nothing when signed out.

    Falls back rather than failing: not being able to reach the catalogue is a reason to show a
    short list and let someone type an id, not a reason for the Settings page to break.
    """
    if not sign_in.connected():
        return []
    _, client = sign_in.http_clients
    try:
        response = await client.get(
            MODELS_URL, params={"client_version": CLIENT_VERSION}, timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return parse_models(response.json()) or FALLBACK_MODELS
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Could not read the ChatGPT model catalogue: %s", error)
        return FALLBACK_MODELS
