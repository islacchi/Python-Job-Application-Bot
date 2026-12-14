"""User settings persisted in the history database."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field, fields

from app import database, paths
from src.llm_matcher import RECOMMENDED_MODEL, is_retired_model


def _default_model() -> str:
    env_model = (os.environ.get("GEMINI_MODEL") or "").strip()
    if env_model and not is_retired_model(env_model):
        return env_model
    return RECOMMENDED_MODEL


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
    model: str = field(default_factory=_default_model)
    min_score: int = 70

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> "AppSettings":
        stored = database.get_all_settings(conn)
        defaults = cls()
        values = {}
        migrated_model = False
        for item in fields(cls):
            raw = stored.get(f"app.{item.name}")
            if raw is None:
                continue
            if item.name == "min_score":
                try:
                    values[item.name] = max(1, min(100, int(raw)))
                except ValueError:
                    continue
            elif item.name == "model":
                if not raw.strip() or is_retired_model(raw):
                    values[item.name] = _default_model()
                    migrated_model = values[item.name] != raw
                else:
                    values[item.name] = raw.strip()
            else:
                values[item.name] = raw
        settings = cls(
            **{**{f.name: getattr(defaults, f.name) for f in fields(cls)}, **values}
        )
        if migrated_model:
            database.set_setting(conn, "app.model", settings.model)
        return settings

    def save(self, conn: sqlite3.Connection) -> None:
        for item in fields(self):
            database.set_setting(conn, f"app.{item.name}", str(getattr(self, item.name)))
