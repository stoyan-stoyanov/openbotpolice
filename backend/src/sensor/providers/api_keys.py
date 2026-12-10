"""The API keys people paste in Settings › Model, in a file of their own in the app's data folder.

A provider's variable in the environment Sensor starts from wins over the file, so development and
CI can set a key without it.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Protocol

from . import PROVIDERS
from .private_file import write_private

KEY_FILE_NAME = ".sensor.env"
# Each provider's key, as the file and the API name it, and the variable that sets it instead.
ENV_KEYS = {provider.key: provider.env for provider in PROVIDERS.values() if provider.key and provider.env}


class KeyStore(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str) -> None: ...

    def delete(self, key: str) -> None: ...


class KeyFile:
    """The keys as a dotenv file, readable by this user only."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()

    def get(self, key: str) -> str | None:
        environment = self._environment_name(key)
        if value := os.getenv(environment):
            return value
        with self._lock:
            return self._read().get(key)

    def set(self, key: str, value: str) -> None:
        self._environment_name(key)
        with self._lock:
            values = self._read()
            values[key] = value
            self._write(values)

    def delete(self, key: str) -> None:
        self._environment_name(key)
        with self._lock:
            values = self._read()
            values.pop(key, None)
            self._write(values)

    @staticmethod
    def _environment_name(key: str) -> str:
        if key in ENV_KEYS:
            return ENV_KEYS[key]
        raise ValueError(f"unsupported secret key: {key}")

    def _read(self) -> dict[str, str]:
        try:
            content = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as error:
            raise RuntimeError(f"Could not read {KEY_FILE_NAME}") from error

        by_environment = {environment: key for key, environment in ENV_KEYS.items()}
        values: dict[str, str] = {}
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            environment, separator, raw_value = line.partition("=")
            key = by_environment.get(environment.strip())
            if not separator or key is None:
                continue
            values[key] = self._decode(raw_value.strip())
        return values

    @staticmethod
    def _decode(raw_value: str) -> str:
        if raw_value.startswith('"'):
            try:
                value = json.loads(raw_value)
            except json.JSONDecodeError:
                return raw_value.strip('"')
            return value if isinstance(value, str) else str(value)
        if len(raw_value) >= 2 and raw_value.startswith("'") and raw_value.endswith("'"):
            return raw_value[1:-1]
        return raw_value

    def _write(self, values: dict[str, str]) -> None:
        """The file with `values`, or no file once there are none."""
        ordered = [key for key in ENV_KEYS if key in values]
        lines = [
            "# Open Bot Police local credentials. Keep this file private and out of Git.",
            *(f"{self._environment_name(key)}={json.dumps(values[key])}" for key in ordered),
            "",
        ]
        try:
            if values:
                write_private(self.path, "\n".join(lines))
            else:
                self.path.unlink(missing_ok=True)
        except OSError as error:
            raise RuntimeError(f"Could not update {KEY_FILE_NAME}") from error


class MemoryKeys:
    """Keys held only in memory, for tests and the live checks."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)
