"""Segmented control: a compact row of exclusive choice buttons."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QWidget


class SegmentedControl(QFrame):
    """Exclusive toggle group used for Dry-run / Send emails, OAuth / App password, etc."""

    changed = Signal(object)

    def __init__(
        self,
        options: Sequence[tuple[str, Any]] | None = None,
        parent: QWidget | None = None,
        *,
        accessible_name: str = "",
        current: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("segmented", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._accessible_name = accessible_name
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []
        self._data: list[Any] = []
        self._current = 0
        self.set_options(options or [], current=current)

    # -- building -----------------------------------------------------------
    def set_options(
        self,
        options: Sequence[tuple[str, Any]],
        *,
        current: Any = None,
    ) -> None:
        for button in self._buttons:
            self._group.removeButton(button)
            button.setParent(None)
            button.deleteLater()
        self._buttons = []
        self._data = []
        for index, (label, data) in enumerate(options):
            button = QPushButton(label, self)
            button.setCheckable(True)
            button.setProperty("segment", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            accessible = f"{self._accessible_name}: {label}" if self._accessible_name else label
            button.setAccessibleName(accessible)
            button.clicked.connect(lambda checked=False, i=index: self._on_clicked(i))
            self._group.addButton(button, index)
            self._layout.addWidget(button)
            self._buttons.append(button)
            self._data.append(data)
        if not self._buttons:
            self._current = 0
            return
        target = 0
        if current is not None:
            found = self._index_of(current)
            if found >= 0:
                target = found
        self._select(target)

    def _index_of(self, data: Any) -> int:
        for index, value in enumerate(self._data):
            if value == data:
                return index
        return -1

    def _select(self, index: int) -> None:
        if index < 0 or index >= len(self._buttons):
            return
        self._current = index
        button = self._buttons[index]
        button.blockSignals(True)
        button.setChecked(True)
        button.blockSignals(False)

    def _on_clicked(self, index: int) -> None:
        if index == self._current:
            self._buttons[index].setChecked(True)
            return
        self._current = index
        self.changed.emit(self._data[index])

    # -- API ----------------------------------------------------------------
    def current_data(self) -> Any:
        if not self._data:
            return None
        return self._data[self._current]

    def current_index(self) -> int:
        return self._current

    def set_current_data(self, data: Any, *, emit: bool = False) -> None:
        index = self._index_of(data)
        if index < 0:
            return
        changed = index != self._current
        self._select(index)
        if emit and changed:
            self.changed.emit(self._data[index])

    def set_current_index(self, index: int, *, emit: bool = False) -> None:
        if 0 <= index < len(self._buttons):
            changed = index != self._current
            self._select(index)
            if emit and changed:
                self.changed.emit(self._data[index])

    def buttons(self) -> list[QPushButton]:
        return list(self._buttons)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 - Qt API
        super().setEnabled(enabled)
        for button in self._buttons:
            button.setEnabled(enabled)


__all__ = ["SegmentedControl"]
