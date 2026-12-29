"""Small formatting helpers shared by the redesigned pages."""

from __future__ import annotations

from datetime import datetime


def format_timestamp(value: str | None) -> str:
    """Render an ISO timestamp as local ``YYYY-MM-DD HH:MM``."""
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(value)


__all__ = ["format_timestamp"]
