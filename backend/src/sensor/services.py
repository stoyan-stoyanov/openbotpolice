"""What one run of Sensor's API holds: the database, the engine, sending to agents, sign-ins and
model catalogues. The routes in `routes/` reach it through `routes.common.ServicesDep`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import steer as steering
from .engine import Engine
from .handoff import Handoff
from .model_registry import ModelRegistry
from .providers.api_keys import KEY_FILE_NAME, KeyFile
from .providers.chatgpt import CREDENTIALS_FILE, CredentialsFile, SignIn
from .providers.gateway import ModelGateway, ReviewModels
from .store import Store


class Services:
    def __init__(
        self,
        data_dir: Path,
        *,
        folders: dict[str, Path] | None = None,
        models: ReviewModels | None = None,
        port: int | None = None,
    ):
        """`folders` points agents at other session folders (a test's); `models` replaces the
        model gateway (the fixture's stand-in); with `port`, the agents' hook script is written to
        reach this run."""
        self.data_dir = data_dir
        self.store = Store(data_dir / "sensor.db")
        self.keys = KeyFile(data_dir / KEY_FILE_NAME)
        # The ChatGPT sign-in, `codex` in settings and the API.
        self.codex = SignIn(CredentialsFile(data_dir / CREDENTIALS_FILE))
        # Release dates for the model lists, from models.dev.
        self.registry = ModelRegistry(data_dir / "models.json")
        self.models = models or ModelGateway(
            self.keys,
            chatgpt=self.codex,
            ollama=lambda: self.store.get_setting("ollama", {}),
            catalogues=lambda: self.store.get_setting("model_capabilities", {}),
        )
        self.engine = Engine(self.store, self.models, folders)
        self.handoff = Handoff(data_dir / "runs")
        # What Sensor's hook sends, which only the hooks route takes; None when there's no hook.
        self.hook_token = steering.write_hook(data_dir, port) if port else None

    def remember_catalogue(self, provider: str, models: list[dict[str, Any]]) -> None:
        """A provider's models as its list gave them, which building a request reads (a model's
        reasoning efforts, its output limit)."""
        known = self.store.get_setting("model_capabilities", {})
        self.store.set_setting("model_capabilities", {**known, provider: {m["id"]: m for m in models}})
