"""Empty state placeholder for tables and text areas."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.widgets import make_button


class EmptyState(QWidget):
    """Icon, short explanation and an optional primary action."""

    actionClicked = Signal()

    def __init__(
        self,
        title: str = "Nothing here yet",
        message: str = "",
        *,
        icon: str = "◇",
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
        action_variant: str = "primary",
    ) -> None:
        super().__init__(parent)
        self._on_action = on_action

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.addStretch(1)

        self.icon_label = QLabel(icon, self)
        self.icon_label.setProperty("emptyIcon", True)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label)

        self.title_label = QLabel(title, self)
        self.title_label.setProperty("emptyTitle", True)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.message_label = QLabel(message, self)
        self.message_label.setProperty("emptyMessage", True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)

        self.action_btn = make_button(action_text or "Action", action_variant)
        self.action_btn.resize(self.action_btn.sizeHint())
        self.action_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.action_btn.clicked.connect(self._trigger)
        layout.addWidget(self.action_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self.action_btn.setVisible(bool(action_text))

        layout.addStretch(1)

    def _trigger(self) -> None:
        self.actionClicked.emit()
        if self._on_action is not None:
            self._on_action()

    # -- API ----------------------------------------------------------------
    def set_title(self, text: str) -> None:
        self.title_label.setText(text)

    def set_message(self, text: str) -> None:
        self.message_label.setText(text)
        self.message_label.setVisible(bool(text))

    def set_icon(self, icon: str) -> None:
        self.icon_label.setText(icon)

    def set_action(self, text: str, callback: Callable[[], None] | None = None) -> None:
        self._on_action = callback
        self.action_btn.setText(text)
        self.action_btn.setAccessibleName(text)
        self.action_btn.setVisible(bool(text))


__all__ = ["EmptyState"]
