"""Pill-shaped status chip with a tinted background."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from ui import theme

STATUS_LABELS: dict[str, str] = {
    "sent": "Sent",
    "dry_run": "Dry run",
    "skipped": "Skipped",
    "error": "Error",
    "failed": "Failed",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "running": "Running",
    "pending": "Scheduled",
    "scheduled": "Scheduled",
    "started": "Started",
    "missed": "Missed",
    "quit": "Quit",
    "applied": "Applied",
    "replied": "Replied",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected",
    "withdrawn": "Withdrawn",
}

# Pipeline stages reuse the status palette.
STAGE_COLORS: dict[str, str] = {
    "applied": "accent",
    "replied": "accent",
    "interview": "warning",
    "offer": "success",
    "rejected": "danger",
    "withdrawn": "muted",
}


def humanize_status(status: str | None) -> str:
    """Return a human-friendly label for a status/stage key."""
    key = (status or "").strip().lower()
    if key in STATUS_LABELS:
        return STATUS_LABELS[key]
    if not key:
        return ""
    return key.replace("_", " ").capitalize()


class StatusChip(QLabel):
    """Compact pill label tinted from the active theme palette."""

    def __init__(
        self,
        text: str = "",
        status: str | None = None,
        parent: QWidget | None = None,
        *,
        neutral: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setProperty("chip", True)
        self._status = ""
        self._neutral = neutral
        self._explicit_text: str | None = None
        if status is None and not neutral and text:
            status = text.strip().lower()
        self.set_status(text, status)
        theme.signals.changed.connect(self._restyle)

    # -- API ----------------------------------------------------------------
    def set_status(self, text: str = "", status: str | None = None) -> None:
        """Update the chip label and its tone.

        ``text`` is shown verbatim when provided and not empty; otherwise the
        label is derived from ``status``.  ``status`` selects the tint.
        """
        key = (status if status is not None else text or "").strip().lower()
        self._status = key
        self._explicit_text = text if text else None
        label = self.text_for(key)
        self.setText(label)
        self._restyle()

    def text_for(self, key: str) -> str:
        if self._explicit_text:
            return self._explicit_text
        return humanize_status(key)

    def status(self) -> str:
        return self._status

    # -- styling ------------------------------------------------------------
    def _colors(self) -> tuple[str, str]:
        t = theme.tokens()
        key = self._status
        if self._neutral or not key:
            return t["muted"], t["input"]
        if key in STAGE_COLORS:
            token = STAGE_COLORS[key]
            base = t.get(token, t["muted"])
        else:
            base = theme.status_color(key)
            if base == t["text"]:
                base = t["muted"]
        return base, base

    def _restyle(self, *_args) -> None:
        color, _bgbase = self._colors()
        qcolor = QColor(color)
        r, g, b = qcolor.red(), qcolor.green(), qcolor.blue()
        self.setStyleSheet(
            "QLabel {"
            f" color: {color};"
            f" background-color: rgba({r}, {g}, {b}, 0.16);"
            f" border: 1px solid rgba({r}, {g}, {b}, 0.38);"
            " border-radius: 10px;"
            " padding: 2px 9px;"
            " font-size: 12px;"
            " font-weight: 600;"
            "}"
        )


__all__ = ["STATUS_LABELS", "StatusChip", "humanize_status"]
