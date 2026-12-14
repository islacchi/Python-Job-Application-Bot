"""Tests for rotating SQLite backups."""

from __future__ import annotations

import sqlite3

from app import backups


def make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO items (name) VALUES ('kept')")
    conn.commit()
    return conn


def test_backup_connection_copies_data(tmp_path):
    source_path = tmp_path / "source.db"
    conn = make_db(source_path)
    try:
        target = backups.backup_connection(conn, "test", folder=tmp_path / "bk", force=True)
        assert target is not None and target.exists()
        copy = sqlite3.connect(target)
        try:
            assert copy.execute("SELECT name FROM items").fetchone()[0] == "kept"
        finally:
            copy.close()
    finally:
        conn.close()


def test_backup_rotates_old_files(tmp_path):
    conn = make_db(tmp_path / "source.db")
    folder = tmp_path / "bk"
    try:
        for _ in range(4):
            backups.backup_connection(conn, "test", folder=folder, keep=2, force=True)
    finally:
        conn.close()
    assert len(list(folder.glob("test-*.db"))) == 2


def test_backup_is_throttled_unless_forced(tmp_path):
    conn = make_db(tmp_path / "source.db")
    folder = tmp_path / "bk"
    try:
        first = backups.backup_connection(
            conn, "test", folder=folder, min_interval_hours=24
        )
        second = backups.backup_connection(
            conn, "test", folder=folder, min_interval_hours=24
        )
        forced = backups.backup_connection(
            conn, "test", folder=folder, min_interval_hours=24, force=True
        )
    finally:
        conn.close()
    assert first is not None
    assert second is None
    assert forced is not None and forced != first


def test_backup_database_file(tmp_path):
    conn = make_db(tmp_path / "source.db")
    conn.close()
    target = backups.backup_database_file(
        tmp_path / "source.db", "apps", folder=tmp_path / "bk", force=True
    )
    assert target is not None and target.exists()
    copy = sqlite3.connect(target)
    try:
        assert copy.execute("SELECT name FROM items").fetchone()[0] == "kept"
    finally:
        copy.close()


def test_backup_missing_file_is_skipped(tmp_path):
    assert (
        backups.backup_database_file(
            tmp_path / "missing.db", "apps", folder=tmp_path / "bk", force=True
        )
        is None
    )
