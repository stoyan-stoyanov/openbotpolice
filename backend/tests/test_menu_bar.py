"""The menu bar's status: it waits for a change, and hears every one it shows."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from support import FINDING, api, claude_turn

from sensor import engine as engine_module
from sensor.main import create_app


async def test_the_menu_bar_waits_for_a_change_rather_than_asking_again(tmp_path):
    app = create_app(tmp_path / "data", token="t", watch=False)
    headers = {"Authorization": "Bearer t"}
    async with api(app) as client:
        first = (await client.get("/api/status", headers=headers)).json()
        waiting = asyncio.create_task(
            client.get("/api/status", params={"version": first["version"], "wait": 5}, headers=headers)
        )
        await asyncio.sleep(0.2)
        assert not waiting.done()
        # Turning the menu bar icon off is a change: the waiting request answers at once.
        settings = (await client.get("/api/notifications/settings", headers=headers)).json()
        await client.put("/api/notifications/settings", json={**settings, "menu_bar": False}, headers=headers)
        answered = (await asyncio.wait_for(waiting, 2)).json()
        assert answered["menu_bar"] is False and answered["version"] > first["version"]


async def test_unwatching_a_project_wakes_the_menu_bar(tmp_path):
    app = create_app(tmp_path / "data", token="t", watch=False)
    store = app.state.services.store
    store.project_watched("/work/a", lambda: True)
    store.add_findings([FINDING])
    headers = {"Authorization": "Bearer t"}
    async with api(app) as client:
        first = (await client.get("/api/status", headers=headers)).json()
        began = time.monotonic()
        waiting = asyncio.create_task(
            client.get("/api/status", params={"version": first["version"], "wait": 5}, headers=headers)
        )
        await asyncio.sleep(0.1)
        await client.put("/api/projects", json={"paths": ["/work/a"], "watched": False}, headers=headers)
        answered = (await waiting).json()
    assert answered["open"] == 0
    assert time.monotonic() - began < 2


async def test_the_menu_bar_hears_when_a_session_stops_working(world, monkeypatch):
    monkeypatch.setattr(engine_module, "WORKING_SECONDS", 2.0)
    w = world()
    w.write(
        w.claude_file(), claude_turn(w.project, "Skip bad rows", start=-5)[:7]
    )  # turn open, last line 1 s ago
    await w.engine.poll()
    assert [s["working"] for s in w.engine.sessions()] == [True]
    ends = w.engine.working_ends()
    assert ends is not None and 0 < ends <= 2.5
    await asyncio.sleep(ends)
    assert [s["working"] for s in w.engine.sessions()] == [False]
    assert w.engine.working_ends() is None


async def test_a_failure_of_a_session_no_longer_watched_isnt_shown(tmp_path):
    app = create_app(tmp_path / "data", token="t", watch=False)
    services = app.state.services
    services.store.project_watched("/work/a", lambda: True)
    services.store.touch_session(
        {
            "id": "claude:s1",
            "source": "claude",
            "project": "/work/a",
            "title": "",
            "branch": "",
            "at": datetime.now(UTC).isoformat(),
            "active": True,
            "working": 0,
        }
    )
    services.engine.errors["claude:s1"] = "Sensor couldn't review this session."
    headers = {"Authorization": "Bearer t"}
    async with api(app) as client:
        assert (await client.get("/api/status", headers=headers)).json()["failing"] is True
        services.store.set_projects(["/work/a"], False)
        assert (await client.get("/api/status", headers=headers)).json()["failing"] is False
