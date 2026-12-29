"""Consistent SQLite backups with rotation.

Uses SQLite's online backup API, so it is safe while the app has the database
open (WAL included).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app import paths

DEFAULT_KEEP = 7
DEFAULT_MIN_INTERVAL_HOURS = 24


def backup_dir() -> Path:
    return paths.app_data_dir() / "backups"


def _rotate(folder: Path, label: str, keep: int) -> None:
    backups = sorted(folder.glob(f"{label}-*.db"))
    for old in backups[:-keep] if keep > 0 else backups:
        old.unlink(missing_ok=True)


def _newest(folder: Path, label: str) -> Path | None:
    backups = sorted(folder.glob(f"{label}-*.db"))
    return backups[-1] if backups else None


def _target_path(folder: Path, label: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"{label}-{stamp}.db"
    counter = 1
    # Two backups can land in the same clock tick (notably on Windows); never
    # overwrite an existing backup with an identical timestamp.
    while target.exists():
        target = folder / f"{label}-{stamp}.{counter}.db"
        counter += 1
    return target


def _should_backup(folder: Path, label: str, min_interval_hours: float) -> bool:
    newest = _newest(folder, label)
    if newest is None:
        return True
    if min_interval_hours <= 0:
        return True
    age = datetime.now() - datetime.fromtimestamp(newest.stat().st_mtime)
    return age >= timedelta(hours=min_interval_hours)


def backup_connection(
    conn: sqlite3.Connection,
    label: str,
    *,
    folder: str | Path | None = None,
    keep: int = DEFAULT_KEEP,
    force: bool = False,
    min_interval_hours: float = DEFAULT_MIN_INTERVAL_HOURS,
) -> Path | None:
    """Back up an open connection. Returns the file, or None when throttled."""
    target_dir = Path(folder) if folder is not None else backup_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    if not force and not _should_backup(target_dir, label, min_interval_hours):
        return None
    target = _target_path(target_dir, label)
    destination = sqlite3.connect(target)
    try:
        conn.backup(destination)
    finally:
        destination.close()
    _rotate(target_dir, label, keep)
    return target


def backup_database_file(
    db_path: str | Path,
    label: str,
    *,
    folder: str | Path | None = None,
    keep: int = DEFAULT_KEEP,
    force: bool = False,
    min_interval_hours: float = DEFAULT_MIN_INTERVAL_HOURS,
) -> Path | None:
    """Back up a database file. Returns the backup, or None when skipped."""
    source_path = Path(db_path)
    if not source_path.exists():
        return None
    target_dir = Path(folder) if folder is not None else backup_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    if not force and not _should_backup(target_dir, label, min_interval_hours):
        return None
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True, timeout=30)
    try:
        target = _target_path(target_dir, label)
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()
    _rotate(target_dir, label, keep)
    return target
