"""Tiny SQLite migration runner shared by both databases."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence

Migration = Callable[[sqlite3.Connection], None]


def apply_migrations(conn: sqlite3.Connection, migrations: Sequence[Migration]) -> int:
    """Apply pending migrations tracked in ``PRAGMA user_version``.

    Returns the number of migrations that ran. Each migration runs inside an
    explicit transaction together with its version bump (DDL included), so a
    failure rolls everything back. Migration functions must not commit.
    """
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    applied = 0
    for version, migration in enumerate(migrations[current:], start=current + 1):
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN")
        try:
            migration(conn)
            conn.execute(f"PRAGMA user_version = {version}")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        applied += 1
    return applied


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])
