"""User settings persisted in the history database."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field, fields

from app import database, paths

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


def _default_resume() -> str:
    return str(paths.default_resume_path())


def _default_csv() -> str:
    return str(paths.default_csv_path())


def _default_db() -> str:
    return str(paths.default_applications_db_path())


@dataclass
class AppSettings:
    """Desktop-app preferences (non-secret values only)."""

    resume_path: str = field(default_factory=_default_resume)
    csv_path: str = field(default_factory=_default_csv)
    db_path: str = field(default_factory=_default_db)
    model: str = field(default_factory=lambda: DEFAULT_MODEL)
    min_score: int = 70

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> "AppSettings":
        stored = database.get_all_settings(conn)
        defaults = cls()
        values = {}
        for item in fields(cls):
            raw = stored.get(f"app.{item.name}")
            if raw is None:
                continue
            if item.name == "min_score":
                try:
                    values[item.name] = max(1, min(100, int(raw)))
                except ValueError:
                    continue
            else:
                values[item.name] = raw
        return cls(**{**{f.name: getattr(defaults, f.name) for f in fields(cls)}, **values})

    def save(self, conn: sqlite3.Connection) -> None:
        for item in fields(self):
            database.set_setting(conn, f"app.{item.name}", str(getattr(self, item.name)))
