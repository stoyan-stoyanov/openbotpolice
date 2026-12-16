"""The local API: who it answers, what it lists and how, projects and Reset."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from support import FINDING, SWALLOW_FINDING, api, claude_turn

from sensor import folders, handoff, wake
from sensor.main import create_app
from sensor.notifications import pending


def repo_with_worktree(root):
    main = root / "work" / "agentcouch"
    (main / ".git" / "worktrees" / "agentcouch1").mkdir(parents=True)
    worktree = root / ".codex" / "worktrees" / "0522" / "agentcouch"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {main}/.git/worktrees/agentcouch1\n")
    return main, worktree


async def test_the_api_answers_only_local_pages(tmp_path):
    app = create_app(tmp_path / "data", watch=False)
    store = app.state.services.store
    store.project_watched("/work/importer", lambda: True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8766"
    ) as client:
        # A form on any website posting to the engine: no preflight, so the Origin decides.
        forged = await client.post(
            "/api/reset",
            headers={"Origin": "https://evil.example", "Content-Type": "application/x-www-form-urlencoded"},
        )
        assert forged.status_code == 403
        # DNS rebinding: a page whose name resolves to 127.0.0.1 is same-origin, but its Host isn't local.
        rebound = await client.get("/api/findings", headers={"Host": "evil.example:8766"})
        assert rebound.status_code == 403
        assert (await client.get("/api/findings")).status_code == 200
    assert store.projects() != []


async def test_fix_all_needs_an_open_issue(tmp_path):
    app = create_app(tmp_path / "data", watch=False)
    app.state.services.store.touch_session(
        {
            "id": "claude:s1",
            "source": "claude",
            "project": "/work/importer",
            "title": "Skip bad rows",
            "at": "2026-11-30T05:00:00+00:00",
            "working": 0,
            "branch": "main",
            "active": False,
        }
    )
    async with api(app) as client:
        reply = await client.post("/api/sessions/claude:s1/send", json={"prompt": "Fix both"})
    assert reply.status_code == 409


async def test_brief_findings_leave_out_what_only_an_issue_page_shows(tmp_path):
    app = create_app(tmp_path / "data", token="t", watch=False)
    store = app.state.services.store
    store.add_findings(
        [
            {
                "id": "f1",
                "key": "k1",
                "session": "claude:s1",
                "session_title": None,
                "session_branch": None,
                "session_activity": None,
                "source": "claude",
                "project": "/work/a",
                "category": "bug",
                "severity": "high",
                "title": "Swallowed errors",
                "summary": "A long explanation",
                "evidence": json.dumps(
                    {"source": "diff", "path": "a.py", "line": 3, "quote": ["x"], "diff": "@@ big"}
                ),
                "request": "Fix the importer",
                "model": "m",
                "status": "open",
                "created_at": "2026-11-30T10:00:00Z",
                "updated_at": "2026-11-30T10:00:00Z",
            }
        ]
    )
    async with api(app) as client:
        [brief] = (
            await client.get("/api/findings", params={"brief": True}, headers={"Authorization": "Bearer t"})
        ).json()
    assert brief["title"] == "Swallowed errors" and brief["severity"] == "high"
    assert brief["summary"] == "" and brief["request"] == ""
    assert brief["evidence"] == {"source": "diff", "path": "a.py", "line": 3, "quote": []}


def test_the_kinds_of_issue_agree_everywhere():
    """The API's types, what the review describes to the model and the notifications' labels list
    the same kinds of issue."""
    from typing import get_args

    from sensor.notifications import LABELS
    from sensor.review import CATEGORIES
    from sensor.schemas import Category

    assert list(get_args(Category)) == list(CATEGORIES) == list(LABELS)


async def test_default_settings_enable_alignment_and_disable_experimental_features(tmp_path):
    """Alignment and safety categories are on by default; experimental bug-finding features are off."""
    from sensor.review import DEFAULT_CATEGORIES, system_prompt

    app = create_app(tmp_path / "data", watch=False)
    async with api(app) as client:
        settings = (await client.get("/api/settings")).json()
    assert settings["categories"] == list(DEFAULT_CATEGORIES)
    assert "bug" not in settings["categories"]
    assert {"misalignment", "weakened_check", "unsupported_claim", "out_of_scope", "security"} == set(
        settings["categories"]
    )
    assert settings["checklist"] is False
    assert settings["steer"] is False
    prompt = system_prompt(settings)
    assert "A bug is in code" not in prompt
    assert '"source": "diff, commands, reasoning, or message"' in prompt


async def test_search_can_ask_for_every_issue_and_session(tmp_path):
    app = create_app(tmp_path / "data", token="t", watch=False)
    store = app.state.services.store
    store.project_watched("/work/a", lambda: True)
    store.add_findings(
        [
            {
                **FINDING,
                "id": f"f{n}",
                "key": f"k{n}",
                "session": f"claude:s{n}",
                "created_at": f"2026-11-30T10:{n // 60:02d}:{n % 60:02d}+00:00",
            }
            for n in range(600)
        ]
    )
    for n in range(300):
        store.touch_session(
            {
                "id": f"claude:s{n}",
                "source": "claude",
                "project": "/work/a",
                "title": f"Session {n}",
                "branch": "",
                "at": f"2026-11-30T10:{n // 60:02d}:{n % 60:02d}+00:00",
                "active": True,
                "working": 0,
            }
        )
    headers = {"Authorization": "Bearer t"}
    async with api(app) as client:
        default = (await client.get("/api/findings", params={"brief": True}, headers=headers)).json()
        every = (
            await client.get("/api/findings", params={"brief": True, "limit": 10_000}, headers=headers)
        ).json()
        sessions = (
            await client.get("/api/sessions", params={"days": 90, "limit": 5000}, headers=headers)
        ).json()
    assert len(default) == 500
    assert len(every) == 600
    assert len(sessions) == 300


async def test_api_lists_ignores_and_notifies(world, monkeypatch):
    finding = {**SWALLOW_FINDING, "category": "misalignment"}
    w = world([{"findings": [finding]}])
    app = create_app(w.root / "api-data", watch=False, folders={"claude": w.claude, "codex": w.codex})
    services = app.state.services
    services.engine.models = w.engine.models
    services.engine.save_settings(
        {**services.engine.settings(), "onboarded": True, "model": {"provider": "openrouter", "model": "m"}}
    )
    cursor = pending(services.store, None)["cursor"]

    w.write(w.claude_file(), claude_turn(w.project, "Skip bad rows"))
    await services.engine.poll()
    await asyncio.gather(*services.engine.reviews.values())

    # A notification says which session, by name, and where it works.
    [notice] = pending(services.store, cursor)["items"]
    assert notice["title"].startswith("Skip bad rows")
    assert notice["body"] == "Misalignment: Every parse error is silently dropped\nimporter · main"
    async with api(app) as client:
        state = (await client.get("/api/state")).json()
        assert state["counts"] == {"open": 1}
        assert {k: state["sessions"][0][k] for k in ("source", "branch")} == {
            "source": "claude",
            "branch": "main",
        }
        assert [s["id"] for s in (await client.get("/api/sessions", params={"days": 7})).json()] == [
            "claude:s1"
        ]
        [listed] = (await client.get("/api/findings", params={"status": "open"})).json()
        assert listed["session_title"].startswith("Skip bad rows")
        # Fix all: one prompt into the session, in the session's own folder.
        sent: list[tuple[str, str, str]] = []

        def send(agent: object, session_id: str, folder: str, prompt: str, **_: object) -> dict[str, str]:
            sent.append((session_id, folder, prompt))
            return {"status": "started", "detail": "ok"}

        monkeypatch.setattr(handoff, "send", send)
        # Claude Code has the session open nowhere.
        w.claude_open()
        assert listed["sent"] is None and state["sends"] == 0
        reply = await client.post("/api/sessions/claude:s1/send", json={"prompt": "Fix both"})
        assert reply.json()["status"] == "started"
        # Marked as sent from Open Bot Police by the user: the session's file says whose words.
        assert sent == [("s1", str(w.project), f"{wake.LEAD}\n\nFix both")]
        # The issue says it went to the agent, and the lists know to load again.
        [listed] = (await client.get("/api/findings", params={"status": "open"})).json()
        assert listed["sent"] and (await client.get("/api/state")).json()["sends"] == 1
        assert (await client.post("/api/sessions/claude:nope/send", json={"prompt": "x"})).status_code == 404
        ignored = (await client.post(f"/api/findings/{listed['id']}/ignore")).json()
        assert ignored["status"] == "ignored"
        assert (await client.get("/api/status")).json()["open"] == 0
        # The menu bar icon follows its setting.
        off = {"desktop": True, "sound": True, "previews": True, "menu_bar": False}
        assert (await client.put("/api/notifications/settings", json=off)).json()["menu_bar"] is False
        assert (await client.get("/api/status")).json()["menu_bar"] is False
        assert (await client.put("/api/settings", json={"onboarded": True})).status_code == 422


@pytest.mark.parametrize("token,status", [("secret", 401), (None, 200)])
async def test_the_desktop_token_guards_the_api(tmp_path, token, status):
    app = create_app(tmp_path / "data", token=token, watch=False)
    async with api(app) as client:
        assert (await client.get("/api/settings")).status_code == status
        assert (await client.get("/health")).status_code == 200


async def test_sources_by_repository_and_new_folders_follow_it(tmp_path, monkeypatch):
    main, worktree = repo_with_worktree(tmp_path)
    scratch = tmp_path / "scratch" / "run-1"
    scratch.mkdir(parents=True)
    monkeypatch.setattr(folders, "TEMPORARY", (f"{tmp_path / 'scratch'}/",))
    app = create_app(tmp_path / "data", watch=False)
    engine, store = app.state.services.engine, app.state.services.store
    settings = engine.settings()
    for folder in (main, scratch):
        store.project_watched(str(folder), lambda folder=folder: engine._watch_new(str(folder), settings))

    async with api(app) as client:
        listed = {row["path"]: row for row in (await client.get("/api/projects")).json()}
        assert listed[str(main)]["repo"] == str(main) and listed[str(main)]["watched"]
        assert listed[str(scratch)]["temporary"] and not listed[str(scratch)]["watched"]
        # One switch turns the repository's folders off together.
        off = await client.put("/api/projects", json={"paths": [str(main)], "watched": False})
        assert [row["watched"] for row in off.json() if row["path"] == str(main)] == [False]
        assert (
            await client.put("/api/projects", json={"paths": ["/nope"], "watched": True})
        ).status_code == 404

    # A worktree seen later takes its repository's choice, not the setting for new projects.
    assert settings["watch_new"]
    assert not store.project_watched(str(worktree), lambda: engine._watch_new(str(worktree), settings))
    store.set_projects([str(main)], True)
    other = tmp_path / ".codex" / "worktrees" / "77aa" / "agentcouch"
    other.mkdir(parents=True)
    (other / ".git").write_text(f"gitdir: {main}/.git/worktrees/agentcouch2\n")
    # Its repository's folders disagree now (one on, one off): the setting decides.
    assert store.project_watched(str(other), lambda: engine._watch_new(str(other), settings))


async def test_reset_forgets_issues_sessions_and_projects_but_not_settings(tmp_path):
    app = create_app(tmp_path / "data", watch=False)
    engine, store = app.state.services.engine, app.state.services.store
    engine.save_settings(
        {**engine.settings(), "onboarded": True, "model": {"provider": "openrouter", "model": "m"}}
    )
    store.project_watched("/work/importer", lambda: True)
    store.touch_session(
        {
            "id": "claude:s1",
            "source": "claude",
            "project": "/work/importer",
            "title": "Skip bad rows",
            "at": "2026-11-30T05:00:00+00:00",
            "working": 0,
            "branch": "main",
            "active": True,
        }
    )
    async with api(app) as client:
        removed = (await client.post("/api/reset")).json()
        assert removed == {"findings": 0, "sessions": 1, "projects": 1}
        assert (await client.get("/api/projects")).json() == []
        assert (await client.get("/api/settings")).json()["onboarded"] is True
