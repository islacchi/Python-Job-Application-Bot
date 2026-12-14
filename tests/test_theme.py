"""Tests for dark/light theming."""

from __future__ import annotations

from app import theme


def test_dark_and_light_stylesheets():
    dark = theme.stylesheet("dark")
    light = theme.stylesheet("light")
    assert "#1b1d21" in dark
    assert "#f3f4f6" in light
    assert dark != light
    # Both themes keep the shared structure.
    assert dark.count("QPushButton") == light.count("QPushButton")


def test_status_and_log_colors_follow_theme():
    assert theme.status_color("sent", "dark") == theme.DARK.success
    assert theme.status_color("failed", "dark") == theme.DARK.danger
    assert theme.log_color("error", "dark") == theme.DARK.danger

    assert theme.status_color("sent", "light") == theme.LIGHT.success
    assert theme.status_color("failed", "light") == theme.LIGHT.danger
    assert theme.log_color("error", "light") == theme.LIGHT.danger


def test_unknown_theme_falls_back_to_dark():
    assert theme.palette("does-not-exist") is theme.DARK
    assert theme.palette("light") is theme.LIGHT


def test_qt_palette_uses_theme_colors():
    from PySide6.QtGui import QPalette

    dark = theme.qt_palette(theme.DARK)
    light = theme.qt_palette(theme.LIGHT)
    assert dark.color(QPalette.ColorRole.Window).name() == theme.DARK.background
    assert light.color(QPalette.ColorRole.Window).name() == theme.LIGHT.background
    assert (
        light.color(QPalette.ColorRole.Highlight).name() == theme.LIGHT.accent
    )
