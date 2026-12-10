"""Files only this user can read: the API keys and the ChatGPT sign-in."""

from __future__ import annotations

import os
import uuid
from pathlib import Path


def write_private(path: Path, text: str) -> None:
    """`text` as the whole of `path`, readable by this user only. Written beside it and swapped in,
    so a write cut short leaves the old file rather than half of the new one. Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        temporary.unlink(missing_ok=True)
