"""SQLite database helpers for job-apply-bot.

Tables:
- applications: tracks evaluated/sent applications (recipient_email UNIQUE for dedupe)
- resume_cache: caches extracted resume text by SHA-256 hash
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.migrations import apply_migrations

PIPELINE_SCHEMA_VERSION = 2


def _migration_1_initial(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL,
            role TEXT NOT NULL,
            recipient_email TEXT NOT NULL UNIQUE,
            fit_score INTEGER,
            subject TEXT,
            body TEXT,
            status TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resume_cache (
            file_hash TEXT PRIMARY KEY,
            extracted_text TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )


def _migration_2_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_applications_recipient ON applications(recipient_email)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_applications_applied_at ON applications(applied_at)"
    )


PIPELINE_MIGRATIONS = [_migration_1_initial, _migration_2_indexes]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection tuned for a local desktop app."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db(db_path: str) -> sqlite3.Connection:
    """Open the pipeline database and apply pending schema migrations."""
    conn = get_connection(db_path)
    apply_migrations(conn, PIPELINE_MIGRATIONS)
    return conn


def get_cached_resume(conn: sqlite3.Connection, file_hash: str) -> Optional[dict[str, Any]]:
    """Return cached resume extraction for the given file hash, or None."""
    cur = conn.execute(
        "SELECT file_hash, extracted_text, extraction_method, updated_at FROM resume_cache WHERE file_hash = ?",
        (file_hash,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return dict(row)


def upsert_resume_cache(
    conn: sqlite3.Connection,
    file_hash: str,
    extracted_text: str,
    extraction_method: str,
) -> None:
    """Insert or update cached resume extraction for a file hash."""
    conn.execute(
        """
        INSERT INTO resume_cache (file_hash, extracted_text, extraction_method, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(file_hash) DO UPDATE SET
            extracted_text = excluded.extracted_text,
            extraction_method = excluded.extraction_method,
            updated_at = excluded.updated_at
        """,
        (file_hash, extracted_text, extraction_method, _utc_now_iso()),
    )
    conn.commit()


def is_already_sent(conn: sqlite3.Connection, recipient_email: str) -> bool:
    """Return True if recipient_email has already been marked as sent."""
    cur = conn.execute(
        "SELECT 1 FROM applications WHERE recipient_email = ? AND status = 'sent' LIMIT 1",
        (recipient_email.strip().lower(),),
    )
    return cur.fetchone() is not None


def log_application(
    conn: sqlite3.Connection,
    *,
    company: str,
    role: str,
    recipient_email: str,
    fit_score: Optional[int],
    subject: str,
    body: str,
    status: str,
    applied_at: Optional[str] = None,
) -> int:
    """Log an application record and return its row id.

    Each recipient has a single row: retries update the existing record
    instead of failing with a UNIQUE constraint error. A record that is
    already ``sent`` is never downgraded.

    Status should be one of: 'dry_run', 'sent', 'skipped'.
    """
    if status not in {"dry_run", "sent", "skipped"}:
        raise ValueError(f"Invalid status: {status}")
    ts = applied_at or _utc_now_iso()
    recipient = recipient_email.strip().lower()
    conn.execute(
        """
        INSERT INTO applications (company, role, recipient_email, fit_score, subject, body, status, applied_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(recipient_email) DO UPDATE SET
            company = excluded.company,
            role = excluded.role,
            fit_score = excluded.fit_score,
            subject = excluded.subject,
            body = excluded.body,
            status = excluded.status,
            applied_at = excluded.applied_at
        WHERE applications.status != 'sent'
        """,
        (
            company,
            role,
            recipient,
            fit_score,
            subject,
            body,
            status,
            ts,
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT id FROM applications WHERE recipient_email = ?", (recipient,)
    ).fetchone()
    return int(row["id"])


def update_application_status(
    conn: sqlite3.Connection, application_id: int, status: str
) -> None:
    """Change the status of an existing application record."""
    if status not in {"dry_run", "sent", "skipped"}:
        raise ValueError(f"Invalid status: {status}")
    conn.execute("UPDATE applications SET status = ? WHERE id = ?", (status, application_id))
    conn.commit()


def delete_application(conn: sqlite3.Connection, application_id: int) -> None:
    """Delete one application record (allows resending to that recipient)."""
    conn.execute("DELETE FROM applications WHERE id = ?", (application_id,))
    conn.commit()


def clear_applications(conn: sqlite3.Connection) -> int:
    """Delete every application record and return how many were removed."""
    cursor = conn.execute("DELETE FROM applications")
    conn.commit()
    return max(0, int(cursor.rowcount))


def list_applications(
    conn: sqlite3.Connection,
    status: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Return recent application records, newest first, with optional filters."""
    query = "SELECT * FROM applications"
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(company LIKE ? OR role LIKE ? OR recipient_email LIKE ? OR subject LIKE ?)")
        params.extend([like, like, like, like])
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def application_status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Return totals per application status (all records)."""
    rows = conn.execute(
        "SELECT status, COUNT(*) AS count FROM applications GROUP BY status"
    ).fetchall()
    return {row["status"]: int(row["count"]) for row in rows}


def local_day_start_iso() -> str:
    """UTC ISO timestamp for local midnight (for daily send limits)."""
    now = datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).isoformat()


def count_sent_since(conn: sqlite3.Connection, since_iso: str) -> int:
    """Count application records marked sent at or after ``since_iso``."""
    row = conn.execute(
        "SELECT COUNT(*) FROM applications WHERE status = 'sent' AND applied_at >= ?",
        (since_iso,),
    ).fetchone()
    return int(row[0])
