"""The database: an older one opens with what was added since."""

from __future__ import annotations

import sqlite3

from sensor import folders
from sensor.store import Store
from sensor.times import now_iso


def test_an_older_database_gets_the_newer_columns(tmp_path, monkeypatch):
    """A database from the first version opens with the columns added since, and projects in
    temporary folders, watched then like any other, stop being watched."""
    import sqlite3

    from sensor import folders

    monkeypatch.setattr(folders, "TEMPORARY", ("/tmp/",))

    path = tmp_path / "sensor.db"
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE streams (path TEXT PRIMARY KEY, source TEXT NOT NULL, session TEXT NOT NULL, "
            "helper INTEGER NOT NULL, offset INTEGER NOT NULL, cutoff TEXT NOT NULL, loaded INTEGER NOT NULL, "
            "context TEXT NOT NULL);"
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, project TEXT NOT NULL, "
            "title TEXT NOT NULL, started_at TEXT NOT NULL, last_activity TEXT NOT NULL, working INTEGER NOT NULL);"
            "CREATE TABLE projects (path TEXT PRIMARY KEY, watched INTEGER NOT NULL, first_seen TEXT NOT NULL, "
            "last_seen TEXT NOT NULL);"
            "INSERT INTO projects VALUES ('/tmp/scratch', 1, 'a', 'a'), ('/work/app', 1, 'a', 'a');"
        )
    db.close()
    store = Store(path)
    assert {row["path"]: row["watched"] for row in store.projects()} == {
        "/tmp/scratch": False,
        "/work/app": True,
    }
    store.touch_session(
        {
            "id": "claude:s",
            "source": "claude",
            "project": "/work/app",
            "title": "t",
            "branch": "main",
            "at": now_iso(),
            "active": True,
            "working": 0,
        }
    )
    assert (store.session("claude:s") or {}).get("branch") == "main"


def test_an_earlier_database_stops_watching_its_temporary_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(folders, "TEMPORARY", ("/private/tmp/",))
    db = sqlite3.connect(tmp_path / "sensor.db")
    db.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, project TEXT NOT NULL, "
        "title TEXT NOT NULL, started_at TEXT NOT NULL, last_activity TEXT NOT NULL, working INTEGER NOT NULL);"
        "CREATE TABLE projects (path TEXT PRIMARY KEY, watched INTEGER NOT NULL, first_seen TEXT NOT NULL, "
        "last_seen TEXT NOT NULL);"
        "INSERT INTO sessions VALUES ('claude:s1', 'claude', '/work/app', 'Fix it', 't', 't', 0);"
        "INSERT INTO projects VALUES ('/work/app', 1, 't', 't'), ('/private/tmp/run/repo', 1, 't', 't');"
    )
    db.commit()
    db.close()
    store = Store(tmp_path / "sensor.db")
    assert {p["path"]: p["watched"] for p in store.projects()} == {
        "/work/app": True,
        "/private/tmp/run/repo": False,
    }
    assert (store.session("claude:s1") or {}).get("branch") == ""
