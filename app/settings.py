"""User settings persisted in the history database."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field, fields

from app import database, paths
from src.llm_matcher import (
    LENGTH_CHOICES,
    RECOMMENDED_MODEL,
    TONE_CHOICES,
    is_retired_model,
)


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


def _default_client_secret() -> str:
    for candidate in (
        paths.app_data_dir() / "client_secret.json",
        paths.project_root() / "client_secret.json",
    ):
        if candidate.exists():
            return str(candidate)
    return ""


DELIVERY_CHOICES = {"auto", "gmail_api", "smtp"}
THEME_CHOICES = {"dark", "light"}


@dataclass
class AppSettings:
    """Desktop-app preferences (non-secret values only)."""

    resume_path: str = field(default_factory=_default_resume)
    csv_path: str = field(default_factory=_default_csv)
    db_path: str = field(default_factory=_default_db)
    model: str = field(default_factory=_default_model)
    min_score: int = 70
    delivery: str = "auto"  # auto | gmail_api | smtp
    gmail_client_secret: str = field(default_factory=_default_client_secret)
    theme: str = "dark"  # dark | light
    send_delay: int = 5  # seconds between emails
    daily_send_cap: int = 0  # 0 = unlimited
    evaluate_workers: int = 1  # concurrent Gemini evaluations (1-5)
    cover_tone: str = "professional"
    cover_length: str = "medium"
    auto_install_updates: bool = False

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> AppSettings:
        stored = database.get_all_settings(conn)
        defaults = cls()
        values: dict[str, object] = {}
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
            elif item.name in {"send_delay", "daily_send_cap", "evaluate_workers"}:
                try:
                    value = int(raw)
                except ValueError:
                    continue
                if item.name == "send_delay":
                    values[item.name] = max(0, min(600, value))
                elif item.name == "daily_send_cap":
                    values[item.name] = max(0, min(1000, value))
                else:
                    values[item.name] = max(1, min(5, value))
            elif item.name == "model":
                if not raw.strip() or is_retired_model(raw):
                    values[item.name] = _default_model()
                    migrated_model = values[item.name] != raw
                else:
                    values[item.name] = raw.strip()
            elif item.name == "delivery":
                values[item.name] = raw if raw in DELIVERY_CHOICES else defaults.delivery
            elif item.name == "theme":
                values[item.name] = raw if raw in THEME_CHOICES else defaults.theme
            elif item.name == "cover_tone":
                values[item.name] = raw if raw in TONE_CHOICES else defaults.cover_tone
            elif item.name == "cover_length":
                values[item.name] = raw if raw in LENGTH_CHOICES else defaults.cover_length
            elif item.name == "auto_install_updates":
                values[item.name] = raw.strip().lower() in {"1", "true", "yes", "on"}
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
