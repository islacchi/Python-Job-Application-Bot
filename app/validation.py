"""Startup configuration checks with actionable messages."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from app import paths
from app.settings import AppSettings


@dataclass(frozen=True)
class Issue:
    level: str  # "error" | "warning"
    field: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.message}"


def validate_config(
    settings: AppSettings, env: Optional[dict[str, str]] = None
) -> list[Issue]:
    """Return errors/warnings for the current configuration."""
    values = os.environ if env is None else env
    issues: list[Issue] = []

    for field, label, kind in (
        ("resume_path", "Resume PDF", "file"),
        ("csv_path", "Jobs CSV", "file"),
        ("db_path", "Applications database", "db"),
    ):
        raw = (getattr(settings, field) or "").strip()
        if not raw:
            issues.append(Issue("error", field, f"{label} path is not set."))
            continue
        path = Path(raw)
        if kind == "file" and not path.exists():
            issues.append(Issue("warning", field, f"{label} not found: {path}"))
        elif kind == "db" and not path.parent.exists():
            issues.append(
                Issue("warning", field, f"Database folder does not exist yet: {path.parent}")
            )

    if not (values.get("GEMINI_API_KEY") or "").strip():
        issues.append(
            Issue(
                "error",
                "GEMINI_API_KEY",
                "Gemini API key is missing (Settings → Credentials).",
            )
        )

    has_smtp = bool(
        (values.get("GMAIL_ADDRESS") or "").strip()
        and (values.get("GMAIL_APP_PASSWORD") or "").strip()
    )
    has_api = paths.gmail_token_path().exists()
    if not has_smtp and not has_api:
        issues.append(
            Issue(
                "warning",
                "GMAIL",
                "No email delivery configured: add a Gmail App Password or connect the Gmail API.",
            )
        )

    if not (settings.model or "").strip():
        issues.append(Issue("warning", "model", "No Gemini model set; the default will be used."))
    if not 1 <= int(settings.min_score) <= 100:
        issues.append(Issue("error", "min_score", "Minimum fit score must be between 1 and 100."))
    return issues


def errors(issues: Iterable[Issue]) -> list[Issue]:
    return [issue for issue in issues if issue.level == "error"]
