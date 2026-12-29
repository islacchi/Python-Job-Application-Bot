"""Centralized design tokens, palette and stylesheet for the redesigned UI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from ui.theme.tokens import (
    DARK,
    LIGHT,
    PALETTES,
    SPACING,
    palette_tokens,
)

QSS_PATH = Path(__file__).with_name("theme.qss")


def _stylesheet_path() -> Path:
    """Locate theme.qss, including inside a PyInstaller bundle."""
    if QSS_PATH.is_file():
        return QSS_PATH
    try:
        from app import paths

        bundled = paths.resource_path("ui/theme/theme.qss")
        if bundled.is_file():
            return bundled
    except Exception:
        pass
    return QSS_PATH


class _ThemeSignals(QObject):
    """Notifies custom-painted widgets when the active palette changes."""

    changed = Signal(str)


signals = _ThemeSignals()
_current_name = "dark"


def current_name() -> str:
    return _current_name


def tokens(name: str | None = None) -> dict[str, str]:
    return palette_tokens(name or _current_name)


def stylesheet(name: str = "dark") -> str:
    """Return the QSS for ``name`` with token placeholders expanded."""
    raw = _stylesheet_path().read_text(encoding="utf-8")
    values = palette_tokens(name)
    # Longest keys first so ``$accent_hover`` is replaced before ``$accent``.
    for key in sorted(values, key=len, reverse=True):
        raw = raw.replace(f"${key}", values[key])
    return raw


def font_families() -> list[str]:
    return ["Segoe UI Variable", "Segoe UI", "Inter"]


def base_font() -> QFont:
    font = QFont()
    font.setFamilies(font_families())
    font.setPixelSize(13)
    return font


def number_font(pixel_size: int = 24, weight: int = 600) -> QFont:
    """Font for numeric values with OpenType tabular figures enabled."""
    font = QFont()
    font.setFamilies(font_families())
    font.setPixelSize(pixel_size)
    font.setWeight(QFont.Weight(weight) if isinstance(weight, int) and weight < 100 else QFont.Weight(weight))
    try:
        font.setFeature(QFont.Tag.fromString("tnum"), 1)
    except Exception:  # pragma: no cover - older Qt without font features
        pass
    return font


def apply_tabular(label, pixel_size: int | None = None, weight: int = 600) -> None:
    """Give a QLabel a font with tabular figures (keeps its size by default)."""
    current = label.font()
    font = number_font(pixel_size or max(12, current.pixelSize() if current.pixelSize() > 0 else 13), int(weight))
    label.setFont(font)


def qt_palette(name: str = "dark") -> QPalette:
    t = palette_tokens(name)
    result = QPalette()
    result.setColor(QPalette.ColorRole.Window, QColor(t["bg"]))
    result.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
    result.setColor(QPalette.ColorRole.Base, QColor(t["panel"]))
    result.setColor(QPalette.ColorRole.AlternateBase, QColor(t["input"]))
    result.setColor(QPalette.ColorRole.ToolTipBase, QColor(t["input"]))
    result.setColor(QPalette.ColorRole.ToolTipText, QColor(t["text"]))
    result.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
    result.setColor(QPalette.ColorRole.Button, QColor(t["input"]))
    result.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
    result.setColor(QPalette.ColorRole.BrightText, QColor(t["danger"]))
    result.setColor(QPalette.ColorRole.Link, QColor(t["accent"]))
    result.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
    result.setColor(QPalette.ColorRole.HighlightedText, QColor(t["on_accent"]))
    result.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["muted"]))
    result.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t["disabled"]))
    result.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t["disabled"]))
    result.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(t["disabled"]))
    return result


def apply_theme(app: QApplication, name: str = "dark") -> None:
    """Apply the redesigned stylesheet and palette to the whole application."""
    global _current_name
    key = name if name in PALETTES else "dark"
    _current_name = key
    app.setStyle("Fusion")
    app.setFont(base_font())
    app.setPalette(qt_palette(key))
    app.setStyleSheet(stylesheet(key))
    signals.changed.emit(key)


def status_color(status: str, name: str | None = None) -> str:
    t = palette_tokens(name)
    return {
        "sent": t["success"],
        "completed": t["success"],
        "dry_run": t["accent"],
        "running": t["accent"],
        "started": t["success"],
        "pending": t["accent"],
        "scheduled": t["accent"],
        "skipped": t["muted"],
        "error": t["danger"],
        "failed": t["danger"],
        "cancelled": t["warning"],
        "quit": t["warning"],
        "missed": t["warning"],
    }.get((status or "").lower(), t["text"])


def log_color(level: str, name: str | None = None) -> str:
    t = palette_tokens(name)
    return {"error": t["danger"], "warning": t["warning"], "success": t["success"]}.get(
        level, t["text"]
    )


__all__ = [
    "DARK",
    "LIGHT",
    "PALETTES",
    "SPACING",
    "apply_tabular",
    "apply_theme",
    "base_font",
    "current_name",
    "font_families",
    "log_color",
    "number_font",
    "palette_tokens",
    "qt_palette",
    "signals",
    "status_color",
    "stylesheet",
    "tokens",
]
