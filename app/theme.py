"""Dark and light Qt themes for the desktop application."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from app.theme_qss import TEMPLATE


@dataclass(frozen=True)
class Palette:
    """Named colors used by the stylesheet and the widgets."""

    name: str
    background: str
    surface: str
    surface_alt: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    success: str
    warning: str
    danger: str


DARK = Palette(
    name="dark",
    background="#1b1d21",
    surface="#24262b",
    surface_alt="#2b2e34",
    border="#3a3e46",
    text="#e8e9ec",
    text_muted="#9aa0aa",
    accent="#4f8cff",
    accent_hover="#6a9dff",
    accent_pressed="#3b74e0",
    success="#3fb950",
    warning="#d29922",
    danger="#f85149",
)

LIGHT = Palette(
    name="light",
    background="#f3f4f6",
    surface="#ffffff",
    surface_alt="#eceef2",
    border="#c8cdd5",
    text="#1f2328",
    text_muted="#5b6270",
    accent="#2563eb",
    accent_hover="#3b7bf0",
    accent_pressed="#1d4ed8",
    success="#1a7f37",
    warning="#9a6700",
    danger="#cf222e",
)

THEMES = {"dark": DARK, "light": LIGHT}
_current = DARK


def palette(name: str) -> Palette:
    """Return the palette for ``name`` (dark when unknown)."""
    return THEMES.get((name or "").lower(), DARK)


def current_palette() -> Palette:
    return _current


def stylesheet(name: str = "dark") -> str:
    return TEMPLATE.substitute(asdict(palette(name)))


def status_color(status: str, palette_name: str | None = None) -> str:
    """Foreground color for an application/run/outcome status."""
    p = palette(palette_name) if palette_name else _current
    return {
        "sent": p.success,
        "completed": p.success,
        "dry_run": p.accent,
        "running": p.accent,
        "skipped": p.text_muted,
        "error": p.danger,
        "failed": p.danger,
        "cancelled": p.warning,
        "quit": p.warning,
        "pending": p.accent,
        "started": p.success,
        "missed": p.warning,
    }.get(status, p.text)


def log_color(level: str, palette_name: str | None = None) -> str:
    """Foreground color for a log level."""
    p = palette(palette_name) if palette_name else _current
    return {"error": p.danger, "warning": p.warning, "success": p.success}.get(level, p.text)


def qt_palette(p: Palette) -> QPalette:
    result = QPalette()
    result.setColor(QPalette.ColorRole.Window, QColor(p.background))
    result.setColor(QPalette.ColorRole.WindowText, QColor(p.text))
    result.setColor(QPalette.ColorRole.Base, QColor(p.surface))
    result.setColor(QPalette.ColorRole.AlternateBase, QColor(p.surface_alt))
    result.setColor(QPalette.ColorRole.ToolTipBase, QColor(p.surface_alt))
    result.setColor(QPalette.ColorRole.ToolTipText, QColor(p.text))
    result.setColor(QPalette.ColorRole.Text, QColor(p.text))
    result.setColor(QPalette.ColorRole.Button, QColor(p.surface_alt))
    result.setColor(QPalette.ColorRole.ButtonText, QColor(p.text))
    result.setColor(QPalette.ColorRole.BrightText, QColor(p.danger))
    result.setColor(QPalette.ColorRole.Link, QColor(p.accent))
    result.setColor(QPalette.ColorRole.Highlight, QColor(p.accent))
    result.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    result.setColor(QPalette.ColorRole.PlaceholderText, QColor(p.text_muted))
    result.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(p.text_muted))
    result.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(p.text_muted)
    )
    return result


def apply_theme(app: QApplication, name: str = "dark") -> None:
    """Apply a theme to the whole application."""
    global _current
    _current = palette(name)
    app.setStyle("Fusion")
    app.setPalette(qt_palette(_current))
    app.setStyleSheet(stylesheet(_current.name))
