"""Sensor's local database: settings, the files it has read, sessions, projects, findings, reviews.

Everything stays in the app's data folder. A transcript's content is kept only as far as a
finding quotes it, with the request it was judged by.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .folders import temporary
from .times import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS streams (
    path TEXT PRIMARY KEY, source TEXT NOT NULL, session TEXT NOT NULL, helper INTEGER NOT NULL,
    offset INTEGER NOT NULL, cutoff TEXT NOT NULL, loaded INTEGER NOT NULL, context TEXT NOT NULL,
    pending TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, project TEXT NOT NULL, title TEXT NOT NULL,
    started_at TEXT NOT NULL, last_activity TEXT NOT NULL, working INTEGER NOT NULL,
    branch TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS sessions_activity ON sessions(last_activity);
CREATE TABLE IF NOT EXISTS projects (
    path TEXT PRIMARY KEY, watched INTEGER NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY, session TEXT NOT NULL, source TEXT NOT NULL, project TEXT NOT NULL,
    key TEXT NOT NULL, category TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL,
    summary TEXT NOT NULL, evidence TEXT NOT NULL, request TEXT NOT NULL, model TEXT NOT NULL,
    status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, steered TEXT,
    late INTEGER NOT NULL DEFAULT 0, checked TEXT, sent TEXT, sends INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS findings_session ON findings(session, status);
CREATE INDEX IF NOT EXISTS findings_created ON findings(created_at);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, at TEXT NOT NULL, model TEXT NOT NULL,
    final INTEGER NOT NULL, found INTEGER NOT NULL, input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, cost REAL, error TEXT, cached_tokens INTEGER, reasoning_tokens INTEGER
);
CREATE INDEX IF NOT EXISTS reviews_at ON reviews(at);
"""


# Columns added after the first version, and their definitions: added to an older database.
ADDED_COLUMNS = (
    # Read but not yet reviewed, kept across a restart.
    ("streams", "pending", "TEXT NOT NULL DEFAULT '[]'"),
    # When a finding went to the agent through its hooks.
    ("findings", "steered", "TEXT"),
    # Whether the review that made it began once the agent had come to a stop.
    ("findings", "late", "INTEGER NOT NULL DEFAULT 0"),
    # The thing a check of the checklist was asked about, for a finding one made.
    ("findings", "checked", "TEXT"),
    # When a prompt with the finding last went to its agent (a note of Steering's, Send, Fix all,
    # or one Sensor sent by itself), and how many did.
    ("findings", "sent", "TEXT"),
    ("findings", "sends", "INTEGER NOT NULL DEFAULT 0"),
    # Cached input and reasoning, where the provider reports them.
    ("reviews", "cached_tokens", "INTEGER"),
    ("reviews", "reasoning_tokens", "INTEGER"),
    ("sessions", "branch", "TEXT NOT NULL DEFAULT ''"),
)

# A project the user stopped watching keeps its findings, out of sight until it's watched again.
WATCHED = "NOT EXISTS (SELECT 1 FROM projects p WHERE p.path = {}.project AND p.watched = 0)"
# A finding with what the interface shows of its session.
FINDING = (
    "SELECT f.*, s.title AS session_title, s.branch AS session_branch, "
    "s.last_activity AS session_activity FROM findings f LEFT JOIN sessions s ON s.id = f.session"
)


class Store:
    def __init__(self, path: Path):
        self.path = path
        # Findings below `min_severity` are kept, and shown only when settings include them (the
        # engine sets this as it reads them).
        self.min_severity = "medium"
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            # A database from before the branch column also predates temporary folders' own
            # default, when projects in them were watched like any other.
            sessions = self._columns(db, "sessions")
            unwatch_temporary = bool(sessions) and "branch" not in sessions
            db.executescript(SCHEMA)
            for table, column, definition in ADDED_COLUMNS:
                if column not in self._columns(db, table):
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            if unwatch_temporary:
                for (folder,) in db.execute("SELECT path FROM projects WHERE watched = 1").fetchall():
                    if temporary(folder):
                        db.execute("UPDATE projects SET watched = 0 WHERE path = ?", (folder,))

    @staticmethod
    def _columns(db: sqlite3.Connection, table: str) -> set[str]:
        return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    # Settings -------------------------------------------------------------------------------

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self.db() as db:
            db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    # Streams: one per transcript file -------------------------------------------------------

    def streams(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM streams").fetchall()
        return [
            {**dict(row), "context": json.loads(row["context"]), "pending": json.loads(row["pending"])}
            for row in rows
        ]

    def save_stream(self, row: dict[str, Any]) -> None:
        with self.db() as db:
            db.execute(
                "INSERT INTO streams VALUES (:path, :source, :session, :helper, :offset, :cutoff, :loaded, "
                ":context, :pending) ON CONFLICT(path) DO UPDATE SET session = excluded.session, "
                "helper = excluded.helper, offset = excluded.offset, cutoff = excluded.cutoff, "
                "loaded = excluded.loaded, context = excluded.context, pending = excluded.pending",
                {**row, "context": json.dumps(row["context"]), "pending": json.dumps(row["pending"])},
            )

    # Sessions and projects ------------------------------------------------------------------

    def touch_session(self, session: dict[str, Any]) -> None:
        with self.db() as db:
            db.execute(
                "INSERT INTO sessions (id, source, project, title, started_at, last_activity, working, branch) "
                "VALUES (:id, :source, :project, :title, :at, :at, MAX(:working, 0), :branch) "
                "ON CONFLICT(id) DO UPDATE SET project = CASE WHEN excluded.project != '' "
                "THEN excluded.project ELSE project END, title = CASE WHEN excluded.title != '' "
                "THEN excluded.title ELSE title END, branch = CASE WHEN excluded.branch != '' "
                "THEN excluded.branch ELSE branch END, "
                # Only what the agent or the user did is activity, not a title or a note the tool
                # rewrote.
                "last_activity = CASE WHEN :active THEN MAX(last_activity, excluded.last_activity) "
                "ELSE last_activity END, working = CASE WHEN :working >= 0 THEN :working ELSE working END",
                session,
            )

    def _severity(self, alias: str) -> str:
        """Leaves findings below `min_severity` out."""
        if self.min_severity == "high":
            return f" AND {alias}.severity = 'high'"
        if self.min_severity == "medium":
            return f" AND {alias}.severity IN ('high', 'medium')"
        return ""

    def shown(self, alias: str, every: bool = False) -> str:
        """The findings the user sees: in watched projects, and at or above `min_severity`.
        `every` severity for what the reviewer itself has to know."""
        return WATCHED.format(alias) + ("" if every else self._severity(alias))

    def sessions(self, since: str, limit: int = 200) -> list[dict[str, Any]]:
        """Sessions active since `since`, and any with open findings, newest first, with how many
        open findings each has."""
        sev = self._severity("f")
        with self.db() as db:
            rows = db.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM findings f WHERE f.session = s.id AND f.status = 'open'"
                f"{sev}) AS open FROM sessions s WHERE (s.last_activity >= ? OR EXISTS (SELECT 1 FROM "
                f"findings f WHERE f.session = s.id AND f.status = 'open'{sev})) AND "
                + WATCHED.format("s")
                + " ORDER BY s.last_activity DESC LIMIT ?",
                (since, limit),
            )
            return [dict(row) for row in rows]

    def session(self, session_id: str) -> dict[str, Any] | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def project_watched(self, path: str, default: Callable[[], bool]) -> bool:
        """Whether a project is watched, adding it as `default()` says the first time it's seen."""
        now = now_iso()
        with self.db() as db:
            row = db.execute("SELECT watched FROM projects WHERE path = ?", (path,)).fetchone()
            if row is not None:
                db.execute("UPDATE projects SET last_seen = ? WHERE path = ?", (now, path))
                return bool(row[0])
        watched = default()
        with self.db() as db:
            db.execute(
                "INSERT INTO projects VALUES (?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET last_seen = ?",
                (path, int(watched), now, now, now),
            )
        return watched

    def projects(self) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute(
                "SELECT p.path, p.watched, p.first_seen, p.last_seen, "
                "(SELECT COUNT(*) FROM sessions s WHERE s.project = p.path) AS sessions "
                "FROM projects p ORDER BY p.last_seen DESC"
            )
            return [{**dict(row), "watched": bool(row["watched"])} for row in rows]

    def reset(self) -> dict[str, int]:
        """Forgets every finding, session and project; settings, sign-ins, what's been read and the
        reviews' costs stay."""
        with self.db() as db:
            return {
                table: db.execute(f"DELETE FROM {table}").rowcount
                for table in ("findings", "sessions", "projects")
            }

    def set_projects(self, paths: list[str], watched: bool) -> bool:
        """Turns folders on or off together: all of them, or none when one isn't known."""
        unique = sorted(set(paths))
        marks = ",".join("?" for _ in unique)
        with self.db() as db:
            known = db.execute(f"SELECT COUNT(*) FROM projects WHERE path IN ({marks})", unique).fetchone()[0]
            if known != len(unique):
                return False
            db.execute(f"UPDATE projects SET watched = ? WHERE path IN ({marks})", (int(watched), *unique))
        return True

    # Findings -------------------------------------------------------------------------------

    def findings(
        self,
        *,
        session: str | None = None,
        status: str | None = None,
        source: str | None = None,
        project: str | None = None,
        limit: int = 500,
        every: bool = False,
        brief: bool = False,
    ) -> list[dict[str, Any]]:
        """The newest `limit` findings the user sees, or `every` severity. `brief` leaves out what
        only an issue's own page shows: its evidence, summary and request."""
        where, values = [self.shown("f", every)], []
        for column, value in (
            ("f.session", session),
            ("f.status", status),
            ("f.source", source),
            ("f.project", project),
        ):
            if value:
                where.append(f"{column} = ?")
                values.append(value)
        query = f"{FINDING} WHERE {' AND '.join(where)} ORDER BY f.created_at DESC LIMIT ?"
        with self.db() as db:
            rows = db.execute(query, (*values, limit)).fetchall()
        return [_brief(finding_row(row)) if brief else finding_row(row) for row in rows]

    def finding(self, finding_id: str) -> dict[str, Any]:
        with self.db() as db:
            row = db.execute(f"{FINDING} WHERE f.id = ?", (finding_id,)).fetchone()
        if row is None:
            raise KeyError("Finding not found")
        return finding_row(row)

    def keys(self, session: str) -> set[str]:
        with self.db() as db:
            rows = db.execute(
                "SELECT key FROM findings WHERE session = ? AND status != 'resolved'", (session,)
            )
            return {row["key"] for row in rows}

    def add_findings(self, rows: list[dict[str, Any]]) -> None:
        with self.db() as db:
            db.executemany(
                "INSERT INTO findings (id, session, source, project, key, category, severity, title, summary, "
                "evidence, request, model, status, created_at, updated_at, late, checked) VALUES (:id, :session, "
                ":source, :project, :key, :category, :severity, :title, :summary, :evidence, :request, :model, "
                ":status, :created_at, :updated_at, :late, :checked)",
                [{"late": 0, "checked": None, **row} for row in rows],
            )

    def resolve(self, ids: set[str]) -> None:
        with self.db() as db:
            # Not one the user ignored while the review ran.
            db.executemany(
                "UPDATE findings SET status = 'resolved', updated_at = ? WHERE id = ? AND status = 'open'",
                [(now_iso(), finding_id) for finding_id in ids],
            )

    def set_status(self, finding_id: str, status: str) -> dict[str, Any]:
        with self.db() as db:
            changed = db.execute(
                "UPDATE findings SET status = ?, updated_at = ? WHERE id = ?", (status, now_iso(), finding_id)
            ).rowcount
        if not changed:
            raise KeyError("Finding not found")
        return self.finding(finding_id)

    def new_findings(self, after: str, limit: int = 20) -> list[dict[str, Any]]:
        """Findings made after the cursor `after`: a time, or a time and an id (`time|id`), so
        findings made at the same moment are never skipped between two calls."""
        at, _, last = after.partition("|")
        with self.db() as db:
            rows = db.execute(
                f"{FINDING} WHERE (f.created_at > ? OR (f.created_at = ? AND f.id > ?)) AND {self.shown('f')} "
                "ORDER BY f.created_at, f.id LIMIT ?",
                (at, at, last if last else "\uffff", limit),
            ).fetchall()
        return [finding_row(row) for row in rows]

    def latest_finding_cursor(self, after: str) -> str | None:
        """Latest `(created_at|id)` across all findings after `after`, so notification polling
        advances past hidden severities instead of re-notifying old history when `min_severity`
        is lowered later."""
        at, _, last = after.partition("|")
        with self.db() as db:
            row = db.execute(
                "SELECT created_at, id FROM findings "
                "WHERE created_at > ? OR (created_at = ? AND id > ?) "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (at, at, last if last else "\uffff"),
            ).fetchone()
        return f"{row['created_at']}|{row['id']}" if row else None

    def take_for_steering(
        self,
        session: str,
        since: str,
        severities: tuple[str, ...],
        per_note: int,
        per_turn: int,
        not_late: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        """The session's open findings made since `since` that haven't gone to the agent, oldest
        first: `per_note` at most, and no more than the turn has left of `per_turn`, marked as
        sent. A finding of a category in `not_late` is left as it is when the review that made it
        began once the agent had come to a stop."""
        now = now_iso()
        marks = ",".join("?" for _ in severities)
        left_out = ",".join("?" for _ in not_late)
        with self.db() as db:
            sent = db.execute(
                "SELECT COUNT(*) FROM findings WHERE session = ? AND steered >= ?", (session, since)
            ).fetchone()[0]
            rows = db.execute(
                f"SELECT * FROM findings f WHERE {WATCHED.format('f')} AND session = ? AND status = 'open' AND steered IS NULL "
                f"AND created_at >= ? AND severity IN ({marks}) "
                f"AND NOT (late = 1 AND category IN ({left_out})) ORDER BY created_at LIMIT ?",
                (session, since, *severities, *not_late, max(0, min(per_note, per_turn - sent))),
            ).fetchall()
            db.executemany(
                "UPDATE findings SET steered = ?, sent = ?, sends = sends + 1 WHERE id = ?",
                [(now, now, row["id"]) for row in rows],
            )
        return [finding_row(row) for row in rows]

    def to_steer(
        self, session: str, since: str, severities: tuple[str, ...], not_late: tuple[str, ...] = ()
    ) -> int:
        """How many of the session's findings `take_for_steering` could take, taking none."""
        marks = ",".join("?" for _ in severities)
        left_out = ",".join("?" for _ in not_late)
        with self.db() as db:
            return db.execute(
                f"SELECT COUNT(*) FROM findings f WHERE {WATCHED.format('f')} AND session = ? AND status = 'open' AND steered IS NULL "
                f"AND created_at >= ? AND severity IN ({marks}) "
                f"AND NOT (late = 1 AND category IN ({left_out}))",
                (session, since, *severities, *not_late),
            ).fetchone()[0]

    # Sent to the agent ----------------------------------------------------------------------

    def mark_sent(self, ids: Iterable[str]) -> None:
        """A prompt with these findings is on its way to their agent."""
        now = now_iso()
        with self.db() as db:
            db.executemany(
                "UPDATE findings SET sent = ?, sends = sends + 1 WHERE id = ? AND status = 'open'",
                [(now, id) for id in ids],
            )

    def unmark_sent(self, ids: Iterable[str]) -> None:
        """That prompt never reached the agent: the findings are as they were before it."""
        with self.db() as db:
            db.executemany(
                "UPDATE findings SET sent = NULL, sends = MAX(sends - 1, 0) WHERE id = ?",
                [(id,) for id in ids],
            )

    def sends(self) -> int:
        """How many prompts findings went out in, counted once for each finding: it changes
        whenever one is sent, which the lists of findings don't show otherwise."""
        with self.db() as db:
            return db.execute("SELECT COALESCE(SUM(sends), 0) FROM findings").fetchone()[0]

    def followable(self, since: str) -> list[str]:
        """The sessions with an open finding made or sent since `since`."""
        with self.db() as db:
            rows = db.execute(
                "SELECT DISTINCT session FROM findings WHERE status = 'open' AND (created_at >= ? OR sent >= ?)",
                (since, since),
            )
            return [row["session"] for row in rows]

    def to_follow(
        self,
        session: str,
        since: str,
        rested: str,
        severities: tuple[str, ...],
        not_late: tuple[str, ...],
        sends: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        """The session's open findings to send its agent now that it has stopped (`rested`: since
        when), oldest first: those made since `since` that never went to it, but for a finding of a
        category in `not_late` whose review began once the agent had stopped; and those sent since
        `since`, before the agent last worked, and still open. None that went `sends` times."""
        marks = ",".join("?" for _ in severities)
        left_out = ",".join("?" for _ in not_late)
        with self.db() as db:
            rows = db.execute(
                f"SELECT * FROM findings f WHERE {WATCHED.format('f')} AND session = ? AND status = 'open' "
                f"AND severity IN ({marks}) AND sends < ? AND ("
                f"(sent IS NULL AND created_at >= ? AND NOT (late = 1 AND category IN ({left_out}))) "
                "OR (sent IS NOT NULL AND sent >= ? AND sent < ?)) ORDER BY created_at LIMIT ?",
                (session, *severities, sends, since, *not_late, since, rested, limit),
            ).fetchall()
        return [finding_row(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with self.db() as db:
            rows = db.execute(
                f"SELECT status, COUNT(*) AS n FROM findings f WHERE {self.shown('f')} GROUP BY status"
            )
            return {row["status"]: row["n"] for row in rows}

    # Reviews --------------------------------------------------------------------------------

    def add_review(self, row: dict[str, Any]) -> None:
        with self.db() as db:
            db.execute(
                "INSERT INTO reviews (session, at, model, final, found, input_tokens, output_tokens, cost, error, "
                "cached_tokens, reasoning_tokens) VALUES (:session, :at, :model, :final, :found, :input_tokens, "
                ":output_tokens, :cost, :error, :cached_tokens, :reasoning_tokens)",
                {"cached_tokens": None, "reasoning_tokens": None, **row},
            )

    def reviews_since(self, since: str) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute(
                "SELECT session, at, model, found, input_tokens, output_tokens, cached_tokens, reasoning_tokens, "
                "cost, error IS NOT NULL AS failed FROM reviews WHERE at >= ? ORDER BY at",
                (since,),
            )
            return [dict(row) for row in rows]

    def findings_since(self, since: str) -> list[dict[str, Any]]:
        """How many visible findings of each category and status were made since `since`."""
        with self.db() as db:
            rows = db.execute(
                f"SELECT f.category, f.status, COUNT(*) AS n FROM findings f "
                f"WHERE f.created_at >= ? AND {self.shown('f')} "
                "GROUP BY f.category, f.status",
                (since,),
            )
            return [dict(row) for row in rows]

    def usage_since(self, since: str) -> dict[str, Any]:
        with self.db() as db:
            row = db.execute(
                "SELECT COUNT(*) AS reviews, COALESCE(SUM(input_tokens), 0) AS input_tokens, "
                "COALESCE(SUM(output_tokens), 0) AS output_tokens, SUM(cost) AS cost, COUNT(cost) AS priced, "
                "SUM(error IS NOT NULL) AS failed FROM reviews WHERE at >= ?",
                (since,),
            ).fetchone()
        return {**dict(row), "failed": row["failed"] or 0}


def _brief(finding: dict[str, Any]) -> dict[str, Any]:
    evidence = finding["evidence"]
    finding["evidence"] = {
        "source": evidence["source"],
        "path": evidence.get("path"),
        "line": evidence.get("line"),
        "quote": [],
    }
    finding["summary"] = finding["request"] = ""
    return finding


def finding_row(row: Any) -> dict[str, Any]:
    finding = dict(row)
    finding["evidence"] = json.loads(finding["evidence"])
    finding.pop("key", None)
    return finding
