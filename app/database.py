"""SQLite storage for desktop-app state.

The history database (``history.db``) is separate from the pipeline database
(``applications.db``) and stores:

* ``runs`` / ``run_items``: every batch executed from the desktop UI
* ``settings``: user preferences (paths, model, score threshold, ...)
* ``window_state``: saved window geometry and tab selection
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.migrations import apply_migrations

HISTORY_SCHEMA_VERSION = 3

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        mode TEXT NOT NULL,
        min_score INTEGER NOT NULL,
        model TEXT,
        resume_path TEXT,
        csv_path TEXT,
        status TEXT NOT NULL,
        evaluated INTEGER NOT NULL DEFAULT 0,
        sent INTEGER NOT NULL DEFAULT 0,
        dry_run INTEGER NOT NULL DEFAULT 0,
        skipped INTEGER NOT NULL DEFAULT 0,
        error TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS run_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        company TEXT,
        role TEXT,
        recipient_email TEXT,
        fit_score INTEGER,
        status TEXT NOT NULL,
        subject TEXT,
        body TEXT,
        error TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_run_items_run_id ON run_items(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_runs_started_at ON runs(started_at)",
    """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS window_state (
        key TEXT PRIMARY KEY,
        value BLOB NOT NULL
    )
    """,
]


def _migration_1_initial(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)


HISTORY_MIGRATIONS = [_migration_1_initial]


def _migration_2_resume_profiles(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resume_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            path TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )


HISTORY_MIGRATIONS.append(_migration_2_resume_profiles)


def _migration_3_scheduled_runs(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS scheduled_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            options_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            started_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_scheduled_runs_status"
        " ON scheduled_runs(status, run_at)"
    )


HISTORY_MIGRATIONS.append(_migration_3_scheduled_runs)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a history database connection tuned for a local desktop app."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_history_db(db_path: str | Path) -> sqlite3.Connection:
    """Open the history database and apply pending schema migrations."""
    conn = connect(db_path)
    apply_migrations(conn, HISTORY_MIGRATIONS)
    return conn


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, str(value), _utc_now_iso()),
    )
    conn.commit()


def get_all_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {row["key"]: row["value"] for row in rows}


def delete_setting(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    conn.commit()


# ---------------------------------------------------------------------------
# Window state
# ---------------------------------------------------------------------------

def save_window_state(conn: sqlite3.Connection, key: str, value: bytes) -> None:
    conn.execute(
        """
        INSERT INTO window_state (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, sqlite3.Binary(value)),
    )
    conn.commit()


def load_window_state(conn: sqlite3.Connection, key: str) -> bytes | None:
    row = conn.execute("SELECT value FROM window_state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    return bytes(row["value"])


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _last_rowid(cursor: sqlite3.Cursor) -> int:
    rowid = cursor.lastrowid
    if rowid is None:
        raise RuntimeError("SQLite did not return a row id for the insert.")
    return int(rowid)


def start_run(
    conn: sqlite3.Connection,
    *,
    mode: str,
    min_score: int,
    model: str,
    resume_path: str,
    csv_path: str,
) -> int:
    """Insert a run row in the ``running`` state and return its id."""
    cur = conn.execute(
        """
        INSERT INTO runs (started_at, mode, min_score, model, resume_path, csv_path, status)
        VALUES (?, ?, ?, ?, ?, ?, 'running')
        """,
        (_utc_now_iso(), mode, min_score, model, resume_path, csv_path),
    )
    conn.commit()
    return _last_rowid(cur)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    evaluated: int = 0,
    sent: int = 0,
    dry_run: int = 0,
    skipped: int = 0,
    error: str | None = None,
) -> None:
    if status not in {"completed", "cancelled", "failed"}:
        raise ValueError(f"Invalid run status: {status}")
    conn.execute(
        """
        UPDATE runs
        SET finished_at = ?, status = ?, evaluated = ?, sent = ?, dry_run = ?, skipped = ?, error = ?
        WHERE id = ?
        """,
        (_utc_now_iso(), status, evaluated, sent, dry_run, skipped, error, run_id),
    )
    conn.commit()


def record_run_item(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    company: str = "",
    role: str = "",
    recipient_email: str = "",
    fit_score: int | None = None,
    status: str = "evaluated",
    subject: str = "",
    body: str = "",
    error: str | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO run_items
            (run_id, company, role, recipient_email, fit_score, status, subject, body, error, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            company,
            role,
            recipient_email,
            fit_score,
            status,
            subject,
            body,
            error,
            _utc_now_iso(),
        ),
    )
    conn.commit()
    return _last_rowid(cur)


def list_runs(
    conn: sqlite3.Connection,
    limit: int = 100,
    status: str | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM runs"
    params: list[Any] = []
    if status:
        query += " WHERE status = ?"
        params.append(status)
    query += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params.extend([limit, max(0, int(offset))])
    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def count_runs(conn: sqlite3.Connection, status: str | None = None) -> int:
    query = "SELECT COUNT(*) FROM runs"
    params: list[Any] = []
    if status:
        query += " WHERE status = ?"
        params.append(status)
    return int(conn.execute(query, params).fetchone()[0])


def get_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row) if row is not None else None


def get_run_items(conn: sqlite3.Connection, run_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM run_items WHERE run_id = ? ORDER BY id",
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def run_counts(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM runs) AS runs,
            (SELECT COUNT(*) FROM run_items) AS items
        """
    ).fetchone()
    return {"runs": int(row["runs"]), "items": int(row["items"])}


# ---------------------------------------------------------------------------
# Resume profiles
# ---------------------------------------------------------------------------

def list_resume_profiles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM resume_profiles ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def save_resume_profile(conn: sqlite3.Connection, name: str, path: str) -> int:
    """Create or update a profile by name and return its id."""
    conn.execute(
        """
        INSERT INTO resume_profiles (name, path, created_at) VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET path = excluded.path
        """,
        (name.strip(), str(path), _utc_now_iso()),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM resume_profiles WHERE name = ?", (name.strip(),)).fetchone()
    return int(row["id"])


def delete_resume_profile(conn: sqlite3.Connection, profile_id: int) -> None:
    conn.execute("DELETE FROM resume_profiles WHERE id = ?", (profile_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Scheduled runs
# ---------------------------------------------------------------------------

SCHEDULE_STATUSES = ("pending", "started", "cancelled", "missed", "failed")


def schedule_run(conn: sqlite3.Connection, run_at: str, options_json: str) -> int:
    """Store a pending scheduled run (``run_at`` is a UTC ISO timestamp)."""
    cur = conn.execute(
        "INSERT INTO scheduled_runs (run_at, options_json, status, created_at)"
        " VALUES (?, ?, 'pending', ?)",
        (run_at, options_json, _utc_now_iso()),
    )
    conn.commit()
    return _last_rowid(cur)


def list_scheduled_runs(
    conn: sqlite3.Connection, status: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    query = "SELECT * FROM scheduled_runs"
    params: list[Any] = []
    if status:
        query += " WHERE status = ?"
        params.append(status)
    query += " ORDER BY run_at LIMIT ?"
    params.append(limit)
    return [dict(row) for row in conn.execute(query, params).fetchall()]


def due_scheduled_runs(conn: sqlite3.Connection, now_iso: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM scheduled_runs WHERE status = 'pending' AND run_at <= ?"
        " ORDER BY run_at",
        (now_iso,),
    ).fetchall()
    return [dict(row) for row in rows]


def mark_scheduled_run(
    conn: sqlite3.Connection, schedule_id: int, status: str, started_at: str | None = None
) -> None:
    if status not in SCHEDULE_STATUSES:
        raise ValueError(f"Invalid schedule status: {status}")
    conn.execute(
        "UPDATE scheduled_runs SET status = ?, started_at = COALESCE(?, started_at)"
        " WHERE id = ?",
        (status, started_at, schedule_id),
    )
    conn.commit()


def cancel_scheduled_run(conn: sqlite3.Connection, schedule_id: int) -> bool:
    """Cancel a pending schedule. Returns True when one was cancelled."""
    cursor = conn.execute(
        "UPDATE scheduled_runs SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
        (schedule_id,),
    )
    conn.commit()
    return cursor.rowcount > 0


def recover_orphaned_runs(conn: sqlite3.Connection) -> int:
    """Mark runs left in 'running' by a previous process as failed.

    Call this once at startup, before any new run can start.
    """
    cursor = conn.execute(
        """
        UPDATE runs
        SET status = 'failed',
            finished_at = ?,
            error = COALESCE(error, 'Interrupted: the app was closed or crashed during this run.')
        WHERE status = 'running'
        """,
        (_utc_now_iso(),),
    )
    conn.commit()
    return max(0, int(cursor.rowcount))
