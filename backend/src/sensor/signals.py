"""A bell requests can wait on: long polls answered as soon as something they show changes."""

from __future__ import annotations

import asyncio
import threading
from contextlib import suppress


class Bell:
    """Counts its rings; `wait(seen, timeout)` returns as soon as it rang since `seen`, or the
    timeout passes. Safe to ring from any thread."""

    def __init__(self) -> None:
        self.rings = 0
        self.closed = False
        self._lock = threading.Lock()
        self._waiting: set[asyncio.Future[None]] = set()

    def ring(self) -> None:
        with self._lock:
            self.rings += 1
            waiting, self._waiting = self._waiting, set()
        for future in waiting:
            with suppress(RuntimeError):
                future.get_loop().call_soon_threadsafe(lambda f=future: f.done() or f.set_result(None))

    def close(self) -> None:
        """Wakes every wait for good: the app is stopping."""
        self.closed = True
        self.ring()

    async def wait(self, seen: int, timeout: float) -> None:
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        with self._lock:
            if self.rings != seen or self.closed:
                return
            self._waiting.add(future)
        try:
            with suppress(TimeoutError):
                await asyncio.wait_for(future, timeout)
        finally:
            with self._lock:
                self._waiting.discard(future)
