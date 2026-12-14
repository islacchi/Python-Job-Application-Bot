"""Tests for the SQLite migration runner."""

from __future__ import annotations

import sqlite3

import pytest

from src.migrations import apply_migrations, schema_version


@pytest.fixture()
def conn(tmp_path):
    connection = sqlite3.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def test_apply_migrations_records_versions(conn):
    calls = []

    def first(c):
        calls.append(1)
        c.execute("CREATE TABLE a (id INTEGER)")

    def second(c):
        calls.append(2)
        c.execute("ALTER TABLE a ADD COLUMN name TEXT")

    assert apply_migrations(conn, [first, second]) == 2
    assert schema_version(conn) == 2
    assert calls == [1, 2]

    # Re-running is a no-op.
    assert apply_migrations(conn, [first, second]) == 0
    assert calls == [1, 2]

    # New migrations are applied on top.
    def third(c):
        calls.append(3)
        c.execute("ALTER TABLE a ADD COLUMN age INTEGER")

    assert apply_migrations(conn, [first, second, third]) == 1
    assert schema_version(conn) == 3
    columns = [row[1] for row in conn.execute("PRAGMA table_info(a)")]
    assert columns == ["id", "name", "age"]


def test_failed_migration_rolls_back(conn):
    def broken(c):
        c.execute("CREATE TABLE b (id INTEGER)")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        apply_migrations(conn, [broken])
    assert schema_version(conn) == 0
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    assert "b" not in tables
