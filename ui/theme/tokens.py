"""Design tokens for the Job Apply Bot desktop UI.

Colour, spacing, radius and typography values live here so every page and
widget draws from one source of truth.  The dark palette is the default.
"""

from __future__ import annotations

DARK: dict[str, str] = {
    "name": "dark",
    "bg": "#15171C",
    "panel": "#1C1F26",
    "panel_alt": "#181B21",
    "input": "#252934",
    "input_hover": "#2B3040",
    "border": "#2E3340",
    "border_strong": "#3A4050",
    "text": "#E6E8EE",
    "muted": "#9AA1AE",
    "disabled": "#6B7280",
    "accent": "#4C8DFF",
    "accent_hover": "#6A9FFF",
    "accent_pressed": "#3A78E6",
    "on_accent": "#0B1220",
    "success": "#3FB97F",
    "warning": "#E5A03A",
    "danger": "#E5534B",
    "danger_hover": "#F06A63",
    "on_danger": "#FFFFFF",
    "selection": "#2A3A5C",
}

LIGHT: dict[str, str] = {
    "name": "light",
    "bg": "#F3F4F6",
    "panel": "#FFFFFF",
    "panel_alt": "#FAFBFC",
    "input": "#EEF1F5",
    "input_hover": "#E5E9F0",
    "border": "#D0D5DD",
    "border_strong": "#B8C0CC",
    "text": "#1B1F27",
    "muted": "#5B6472",
    "disabled": "#98A1AE",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_pressed": "#1E40AF",
    "on_accent": "#FFFFFF",
    "success": "#1A7F37",
    "warning": "#9A6700",
    "danger": "#CF222E",
    "danger_hover": "#B31B26",
    "on_danger": "#FFFFFF",
    "selection": "#D6E4FF",
}

PALETTES = {"dark": DARK, "light": LIGHT}

SPACING = {
    "page": 24,
    "gap": 16,
    "inner": 12,
    "radius_card": 8,
    "radius_control": 6,
}

# Typography scale (pixels) and weights.
FONT_TITLE = 20       # semibold
FONT_SECTION = 14     # semibold
FONT_BODY = 13
FONT_META = 12
FONT_STAT = 28
FONT_BRAND = 15


def palette_tokens(name: str | None = None) -> dict[str, str]:
    """Return a palette dictionary (falls back to the dark palette)."""
    key = (name or "dark").lower()
    return dict(PALETTES.get(key, DARK))


__all__ = [
    "DARK",
    "LIGHT",
    "PALETTES",
    "SPACING",
    "FONT_TITLE",
    "FONT_SECTION",
    "FONT_BODY",
    "FONT_META",
    "FONT_STAT",
    "FONT_BRAND",
    "palette_tokens",
]
