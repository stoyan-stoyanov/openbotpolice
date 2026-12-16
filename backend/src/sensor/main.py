"""Sensor's local API: bound to 127.0.0.1 and, in the desktop app, protected by a per-launch token.

`create_app` builds it over one data folder. The routes, by area, are in `routes/`; what they share
(the database, the engine, sending to agents, sign-ins) is `services.Services`.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from . import __version__
from . import schemas as api
from .routes import ROUTERS
from .services import Services

logger = logging.getLogger(__name__)

# The interface in development, and the desktop app's page on macOS and on Linux.
ORIGINS = ["http://127.0.0.1:5174", "http://localhost:5174", "tauri://localhost", "http://tauri.localhost"]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _plain_validation_error(error: Exception) -> str:
    parts = []
    for item in getattr(error, "errors", lambda: [])():
        loc = " › ".join(str(piece) for piece in item.get("loc", ()) if piece not in ("body",))
        msg = str(item.get("msg", "")).removeprefix("Value error, ")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "The request was not valid."


def create_app(
    data_dir: Path,
    *,
    token: str | None = None,
    folders: dict[str, Path] | None = None,
    models: Any = None,
    watch: bool = True,
    port: int | None = None,
    install: bool = True,
) -> FastAPI:
    """The API over one data folder. `token` None leaves it open, for development and tests;
    `watch` False doesn't read sessions (the schema's generation). See `Services` for the rest."""
    services = Services(data_dir, folders=folders, models=models, port=port, install=install)
    engine = services.engine

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        tasks: list[asyncio.Task[Any]] = [asyncio.create_task(services.registry.refresh())]
        if watch:
            tasks.append(asyncio.create_task(engine.run()))
        try:
            yield
        finally:
            engine.news.close()
            engine.waker.bell.close()
            reviews = engine.tasks()
            for task in [*tasks, *reviews]:
                task.cancel()
            await asyncio.gather(*tasks, *reviews, return_exceptions=True)
            await services.codex.cancel_login()

    app = FastAPI(title="Open Bot Police Local API", version=__version__, lifespan=lifespan)
    app.state.services = services
    app.state.token = token

    @app.exception_handler(RequestValidationError)
    async def plain_validation_errors(_: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": _plain_validation_error(error)})

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Response:
        """Only this computer's own pages: a request for another host name (a web page that
        rebinds its name to 127.0.0.1) or a change from another site is refused, with or without
        a token."""
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
        origin = request.headers.get("origin")
        if host not in LOCAL_HOSTS or (
            origin and origin not in ORIGINS and request.method not in ("GET", "HEAD", "OPTIONS")
        ):
            return JSONResponse({"detail": "Open Bot Police only answers this computer's own pages."}, 403)
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=api.Health)
    async def health() -> dict[str, Any]:
        return {
            "status": "healthy",
            "service": "Open Bot Police",
            "version": __version__,
            "data_dir": str(data_dir),
        }

    for router in ROUTERS:
        app.include_router(router)
    return app


def development_app() -> FastAPI:
    """`uvicorn --factory sensor.main:development_app`: open, on `SENSOR_DATA_DIR` or ./.sensor-data.
    With `SENSOR_FIXTURE=1` reviews use a stand-in model, so the app runs with no account."""
    data_dir = Path(os.environ.get("SENSOR_DATA_DIR") or Path.cwd() / ".sensor-data")
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=os.environ.get("SENSOR_LOG_LEVEL", "INFO"))
    models = None
    if os.environ.get("SENSOR_FIXTURE") == "1":
        from .fixture import FixtureGateway

        models = FixtureGateway()
    return create_app(data_dir, token=os.environ.get("SENSOR_TOKEN") or None, models=models)
