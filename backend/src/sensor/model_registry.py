"""Release dates for the model lists people choose from, from the models.dev registry.

ChatGPT and Gemini give no date, and OpenRouter's is the day a model was listed there, so one
source dates every provider's models. The registry is fetched at startup and refreshed daily, and
only the dates are kept: the full registry is several megabytes of JSON, and parsing it whole held
tens of megabytes the engine never gave back.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from .providers import PROVIDERS

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
# A day: models are added far less often, and the dates of those listed don't change.
REFRESH_AFTER = 24 * 60 * 60
# Seconds to download the registry, several megabytes.
DOWNLOAD_TIMEOUT_SECONDS = 30

Fetch = Callable[[], Awaitable[bytes]]


async def _download() -> bytes:
    async with httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=True) as client:
        response = await client.get(MODELS_DEV_URL)
        response.raise_for_status()
        return response.content


def _slim(item: dict[str, Any]) -> Any:
    """While parsing: a model's entry as just its release date, so the rest of the registry is
    never held at once."""
    if "limit" in item or "release_date" in item:
        return {"release_date": item.get("release_date")}
    if "models" in item:
        return {"models": item["models"]}
    return item


def _parse(content: bytes) -> dict[str, dict[str, str]]:
    return _release_dates(json.loads(content, object_hook=_slim))


def _models(raw: Any):
    """Each provider's models as (provider id, model id, entry), skipping any entry not shaped as
    the registry's are: one malformed model doesn't cost the rest."""
    if not isinstance(raw, dict):
        return
    for provider_id, provider in raw.items():
        models = provider.get("models") if isinstance(provider, dict) else None
        if not isinstance(models, dict):
            continue
        for model_id, model in models.items():
            if isinstance(model, dict):
                yield provider_id, model_id, model


def _release_dates(raw: Any) -> dict[str, dict[str, str]]:
    """Provider id → model id → release date, without the few given only to the month."""
    dates: dict[str, dict[str, str]] = {}
    for provider_id, model_id, model in _models(raw):
        value = model.get("release_date")
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            dates.setdefault(provider_id, {})[model_id] = value
    return dates


def _tail(model: str) -> str:
    """`openai/gpt-6-astra:official` and `gpt-6-astra` are the same model."""
    return model.rsplit("/", 1)[-1].split(":", 1)[0]


def _find(dates: dict[str, dict[str, str]], provider: str, model: str) -> str | None:
    """A model's release date in its provider's lists on models.dev (`Provider.models_dev`), by its
    exact id and then by its name without a vendor."""
    known = PROVIDERS[provider].models_dev if provider in PROVIDERS else ()
    pools = [dates.get(name, {}) for name in known]
    for pool in pools:
        if model in pool:
            return pool[model]
    tail = _tail(model)
    for pool in pools:
        for name, value in pool.items():
            if _tail(name) == tail:
                return value
    return None


class ModelRegistry:
    """The models.dev release dates, kept beside the app's data as just those."""

    def __init__(self, path: Path):
        self.path = path
        self.dates: dict[str, dict[str, str]] = {}
        self.load()

    def load(self) -> None:
        # Earlier versions kept each model's input limit beside its date; it's left unread.
        try:
            self.dates = json.loads(self.path.read_bytes())["dates"]
            if not isinstance(self.dates, dict):
                raise TypeError("not the registry's shape")
        except (OSError, ValueError, KeyError, TypeError):
            self.dates = {}
        # The whole registry, as earlier versions kept it: what's needed from it, then gone. Kept
        # as old as it was, so it's refreshed when it would have been.
        whole = self.path.with_name("models-dev.json")
        if whole.exists():
            try:
                if not self.dates:
                    fetched = whole.stat().st_mtime
                    self._keep(_parse(whole.read_bytes()))
                    os.utime(self.path, (fetched, fetched))
                whole.unlink()
            except (OSError, ValueError, TypeError, AttributeError, RecursionError):
                pass

    def _keep(self, dates: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps({"dates": dates}, separators=(",", ":")))
        temporary.replace(self.path)
        self.dates = dates

    def stale(self) -> bool:
        """A day old, or holding nothing: a file that couldn't be read is fetched again at once."""
        if not self.dates:
            return True
        try:
            return time.time() - self.path.stat().st_mtime > REFRESH_AFTER
        except OSError:
            return True

    async def refresh(self, fetch: Fetch | None = None) -> bool:
        """Fetch a fresh copy once the one on disk is a day old.

        Never raises: without the registry the lists are undated, and the app still starts and
        runs offline.
        """
        if not self.stale():
            return False
        try:
            dates = _parse(await (fetch or _download)())
            if not dates:
                raise ValueError("the registry dated no models")
        except Exception as error:  # noqa: BLE001 - every failure means "keep what we have"
            logger.warning("Could not refresh the model registry from %s: %s", MODELS_DEV_URL, error)
            return False
        self._keep(dates)
        return True

    def dated(self, provider: str, models: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A provider's catalogue with each model's release date, None where it is not known."""
        return [{**model, "release_date": _find(self.dates, provider, model["id"])} for model in models]
