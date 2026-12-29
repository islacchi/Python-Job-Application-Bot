"""Reusable card surface replacing QGroupBox borders."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class Card(QFrame):
    """A padded panel with an optional header (title + right-aligned actions).

    Usage::

        card = Card("Matching")
        card.add_widget(row_widget)
        card.add_action(QPushButton("Reset"))
    """

    def __init__(
        self,
        title: str = "",
        parent: QWidget | None = None,
        *,
        padding: int = 16,
        spacing: int = 12,
    ) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._padding = padding

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = QWidget(self)
        self.header.setObjectName("CardHeader")
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(16, 12, 12, 10)
        header_layout.setSpacing(8)

        self.title_label = QLabel(title, self.header)
        self.title_label.setProperty("role", "section")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        header_layout.addWidget(self.title_label, 0)
        header_layout.addStretch(1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(6)
        header_layout.addLayout(self.actions_layout)
        self._header_layout = header_layout

        self.divider = QFrame(self)
        self.divider.setProperty("divider", True)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(padding, padding, padding, padding)
        self.body_layout.setSpacing(spacing)

        outer.addWidget(self.header)
        outer.addWidget(self.divider)
        outer.addWidget(self.body, 1)

        self._title = title
        self._sync_header()

    # -- header -------------------------------------------------------------
    def set_title(self, title: str) -> None:
        self._title = title or ""
        self.title_label.setText(self._title)
        self._sync_header()

    def title(self) -> str:
        return self._title

    def add_action(self, widget: QWidget) -> QWidget:
        """Add a widget to the right side of the header and return it."""
        self.actions_layout.addWidget(widget)
        self._sync_header()
        return widget

    def add_actions_stretch(self) -> None:
        self.actions_layout.addStretch(1)

    def _sync_header(self) -> None:
        has_actions = self.actions_layout.count() > 0
        visible = bool(self._title) or has_actions
        self.header.setVisible(visible)
        self.divider.setVisible(visible)

    # -- body ---------------------------------------------------------------
    def add_widget(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self.body_layout.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout, stretch: int = 0):
        self.body_layout.addLayout(layout, stretch)
        return layout

    def add_stretch(self, stretch: int = 1) -> None:
        self.body_layout.addStretch(stretch)

    def set_body_margins(self, left: int, top: int, right: int, bottom: int) -> None:
        self.body_layout.setContentsMargins(left, top, right, bottom)


__all__ = ["Card"]
