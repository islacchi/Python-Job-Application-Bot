"""Reusable UI widgets and helpers for the Job Apply Bot desktop UI."""

from __future__ import annotations

from PySide6.QtWidgets import QPushButton, QWidget


def repolish(widget: QWidget) -> None:
    """Re-evaluate the stylesheet after changing a dynamic property."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def set_variant(button: QPushButton, variant: str) -> None:
    """Set the visual variant (primary, ghost, danger, dangerFilled, link)."""
    button.setProperty("variant", variant)
    repolish(button)


def make_button(
    text: str,
    variant: str = "",
    *,
    tooltip: str = "",
    accessible_name: str = "",
    object_name: str = "",
) -> QPushButton:
    """Create a themed push button.

    ``variant`` may be ``primary``, ``ghost``, ``danger``, ``dangerFilled`` or
    ``link``; an empty string selects the default secondary style.
    """
    button = QPushButton(text)
    if variant and variant != "secondary":
        button.setProperty("variant", variant)
    if tooltip:
        button.setToolTip(tooltip)
    button.setAccessibleName(accessible_name or text.replace("&", "").replace("…", "").strip())
    if object_name:
        button.setObjectName(object_name)
    return button


__all__ = ["make_button", "repolish", "set_variant"]
