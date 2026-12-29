"""Stat tile: large tabular number above a small muted label."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.theme import number_font


class StatTile(QFrame):
    """Fixed-height counter card used on Dashboard and Campaign."""

    def __init__(self, label: str, value: int | str = 0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("statTile", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(88)
        self.setMaximumHeight(104)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)

        self.value_label = QLabel(str(value), self)
        self.value_label.setObjectName("StatValue")
        self.value_label.setFont(number_font(28, 600))
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setMinimumHeight(36)
        self.value_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

        self.caption_label = QLabel(label, self)
        self.caption_label.setProperty("role", "meta")
        self.caption_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(self.value_label)
        layout.addWidget(self.caption_label)

        self.setToolTip(label)

    # -- API ----------------------------------------------------------------
    def set_value(self, value: int | str) -> None:
        self.value_label.setText(str(value))

    def value(self) -> str:
        return self.value_label.text()

    def set_caption(self, text: str) -> None:
        self.caption_label.setText(text)

    def caption(self) -> str:
        return self.caption_label.text()

    # Backwards-friendly alias.
    @property
    def caption_widget(self) -> QLabel:
        return self.caption_label


__all__ = ["StatTile"]
