"""What the app shows and what the user sets: the state, sessions, analytics, the menu bar's status,
settings, Steering, sending to open sessions, projects and Reset.

The routes that read or change the engine's streams and reviews are async: they run on the event
loop, as the engine does, never beside it in a worker thread.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import notifications, wake
from .. import schemas as api
from .. import steer as steering
from ..agents import repository
from ..analytics import analytics
from ..folders import temporary
from ..services import Services
from ..times import iso
from .common import ServicesDep, authorize

router = APIRouter(dependencies=[Depends(authorize)])


@router.get("/api/state", response_model=api.State)
async def state(services: ServicesDep) -> dict[str, Any]:
    engine, store = services.engine, services.store
    # Today as the user's clock has it, as Analytics counts it.
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return {
        "settings": engine.settings(),
        "agents": [agent.info() for agent in engine.agents.values()],
        "sessions": engine.sessions(),
        "counts": store.counts(),
        "usage_today": store.usage_since(iso(midnight)),
        "runs": [*services.handoff.runs.recent(), *engine.waker.recent()],
        "sends": store.sends(),
    }


@router.get("/api/sessions", response_model=list[api.Session])
async def get_sessions(
    services: ServicesDep,
    days: Annotated[int, Query(ge=1, le=90)] = 1,
    limit: Annotated[int, Query(ge=1, le=20_000)] = 200,
) -> list[dict[str, Any]]:
    """Sessions active in the last `days` days, and any with open issues, newest first."""
    return services.engine.sessions(hours=days * 24, limit=limit)


@router.get("/api/analytics", response_model=api.Analytics)
def get_analytics(services: ServicesDep, days: Annotated[int, Query(ge=1, le=365)] = 7) -> dict[str, Any]:
    return analytics(services.store, days)


@router.get("/api/status", response_model=api.TrayStatus)
async def status(
    services: ServicesDep, version: int | None = None, wait: Annotated[float, Query(ge=0, le=30)] = 0
) -> dict[str, Any]:
    """What the menu bar shows. Given the `version` it last saw, it waits up to `wait` seconds for
    something to change, so the menu bar asks again only when it has."""
    engine, store = services.engine, services.store
    if version is not None and wait:
        # Nothing rings when a session stops counting as working: the wait ends then instead.
        ends = engine.working_ends()
        await engine.changes.wait(version, wait if ends is None else min(wait, ends))
    settings = engine.settings()
    sessions = engine.sessions()
    return {
        "enabled": settings["enabled"],
        "onboarded": settings["onboarded"],
        "menu_bar": notifications.settings(store)["menu_bar"],
        "open": store.counts().get("open", 0),
        "working": sum(s["working"] for s in sessions),
        "reviewing": len(engine.reviewing()),
        # Only a session the app lists can show why: one no longer watched, or too old to be
        # listed, doesn't keep the menu bar saying a review failed.
        "failing": any(s["error"] for s in sessions),
        "version": engine.changes.rings,
    }


@router.get("/api/settings", response_model=api.Settings)
async def get_settings(services: ServicesDep) -> dict[str, Any]:
    return services.engine.settings()


@router.put("/api/settings", response_model=api.Settings)
async def put_settings(payload: api.SettingsUpdate, services: ServicesDep) -> dict[str, Any]:
    engine = services.engine
    if payload.onboarded and payload.model is None:
        raise HTTPException(422, "Pick a reviewer model first.")
    if not payload.categories:
        raise HTTPException(422, "Pick at least one thing for Open Bot Police to look for.")
    settings = payload.model_dump()
    if payload.model is not None:
        try:
            services.models.validate_reasoning(payload.model)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        settings["model"] = payload.model.model_dump(exclude_none=True)
    # Steering goes with the hooks it added: only /api/steer turns it on or off.
    current = engine.settings()
    settings["steer"] = current["steer"]
    if "steer_sources" in current:
        settings["steer_sources"] = current["steer_sources"]
    saved = engine.save_settings(settings)
    # The hooks that wait in open sessions follow what's watched.
    services.sync_hooks()
    return saved


@router.get("/api/steer", response_model=api.SteerState)
async def get_steer(services: ServicesDep) -> dict[str, Any]:
    return steering.state(services.data_dir, services.engine)


@router.put("/api/steer", response_model=api.SteerState)
async def put_steer(payload: api.SteerUpdate, services: ServicesDep) -> dict[str, Any]:
    """A user can authorize just one agent at a time, even after an upgrade."""
    engine = services.engine
    agent = (
        engine.agents.get(payload.tool)
        if payload.tool is not None
        else next((a for a in engine.agents.values() if a.legacy_steering), None)
    )
    if not agent or not (path := agent.hooks_file()):
        raise HTTPException(422, "Choose an agent that supports Steering.")
    settings = engine.settings()
    selected = {a.id for a in engine.agents.values() if steering.selected(settings, a)}
    try:
        if payload.enabled:
            if not path.parent.is_dir():
                raise ValueError(f"Open {agent.name} once before adding hooks.")
            steering.install(path, services.data_dir, agent.id)
            selected.add(agent.id)
        else:
            steering.remove(path, services.data_dir, agent.id)
            selected.discard(agent.id)
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from error
    engine.steerer.received.pop(agent.id, None)
    engine.save_settings({**settings, "steer": bool(selected), "steer_sources": sorted(selected)})
    return steering.state(services.data_dir, engine)


@router.get("/api/wake", response_model=api.WakeState)
async def get_wake(services: ServicesDep) -> dict[str, Any]:
    """The hooks that wait in open sessions, put back first where something took them out of an
    agent's hooks file."""
    services.sync_hooks()
    return wake.state(services.data_dir, services.engine)


def _projects(services: Services) -> list[dict[str, Any]]:
    return [
        {**row, "repo": repository(row["path"]), "temporary": temporary(row["path"])}
        for row in services.store.projects()
    ]


@router.get("/api/projects", response_model=list[api.Project])
async def projects(services: ServicesDep) -> list[dict[str, Any]]:
    return _projects(services)


@router.put("/api/projects", response_model=list[api.Project])
async def put_project(payload: api.ProjectUpdate, services: ServicesDep) -> list[dict[str, Any]]:
    if not services.engine.set_watched(payload.paths, payload.watched):
        raise HTTPException(404, "Project not found")
    return _projects(services)


@router.post("/api/reset", response_model=api.ResetResult)
async def reset(services: ServicesDep) -> dict[str, int]:
    """Forgets every finding, session and project. Settings, sign-ins, what's been read and the
    reviews' costs stay."""
    return services.engine.reset()
