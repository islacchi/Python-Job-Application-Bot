"""Right-side overlay drawer used for row editors and detail panels."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class Drawer(QFrame):
    """An overlay panel anchored to the right edge of its parent widget.

    The drawer is a child of the page so it slides over the content without
    stealing layout space.  It closes on Escape or the header close button.
    """

    closed = Signal()

    def __init__(
        self,
        parent: QWidget,
        title: str = "",
        *,
        width: int = 440,
    ) -> None:
        super().__init__(parent)
        self._parent_widget = parent
        self._preferred_width = width
        self._is_open = False

        self.setProperty("drawer", True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoFillBackground(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget(self)
        header.setObjectName("DrawerHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 14, 10, 12)
        header_layout.setSpacing(8)
        self.title_label = QLabel(title, header)
        self.title_label.setProperty("role", "section")
        self.title_label.setWordWrap(True)
        header_layout.addWidget(self.title_label, 1)
        self.close_btn = QToolButton(header)
        self.close_btn.setText("✕")
        self.close_btn.setProperty("iconButton", True)
        self.close_btn.setToolTip("Close panel (Esc)")
        self.close_btn.setAccessibleName("Close panel")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.close_drawer)
        header_layout.addWidget(self.close_btn)
        outer.addWidget(header)

        divider = QFrame(self)
        divider.setProperty("divider", True)
        outer.addWidget(divider)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget(self.scroll_area)
        self.body_layout = QVBoxLayout(self._body)
        self.body_layout.setContentsMargins(16, 16, 16, 16)
        self.body_layout.setSpacing(12)
        self.scroll_area.setWidget(self._body)
        outer.addWidget(self.scroll_area, 1)

        self.footer = QWidget(self)
        self.footer.setObjectName("DrawerFooter")
        footer_outer = QVBoxLayout(self.footer)
        footer_outer.setContentsMargins(0, 0, 0, 0)
        footer_outer.setSpacing(0)
        footer_divider = QFrame(self.footer)
        footer_divider.setProperty("divider", True)
        footer_outer.addWidget(footer_divider)
        self.footer_layout = QHBoxLayout()
        self.footer_layout.setContentsMargins(16, 12, 16, 14)
        self.footer_layout.setSpacing(8)
        footer_outer.addLayout(self.footer_layout)
        self.footer.setVisible(False)
        outer.addWidget(self.footer)

        self.hide()
        parent.installEventFilter(self)

    # -- API ----------------------------------------------------------------
    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def title(self) -> str:
        return self.title_label.text()

    def add_widget(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self.body_layout.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout, stretch: int = 0):
        self.body_layout.addLayout(layout, stretch)
        return layout

    def add_stretch(self, stretch: int = 1) -> None:
        self.body_layout.addStretch(stretch)

    def add_footer_widget(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self.footer_layout.addWidget(widget, stretch)
        self.footer.setVisible(True)
        return widget

    def add_footer_stretch(self) -> None:
        self.footer_layout.addStretch(1)
        self.footer.setVisible(True)

    def is_open(self) -> bool:
        return self._is_open

    def open(self) -> None:  # noqa: A003 - intentional short API
        self._reposition()
        self._is_open = True
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        first = self._first_focusable()
        if first is not None:
            first.setFocus(Qt.FocusReason.OtherFocusReason)

    # Clearer alias; ``open`` is kept because it reads naturally at call sites.
    open_drawer = open

    def close_drawer(self) -> None:
        if not self._is_open and not self.isVisible():
            return
        self._is_open = False
        self.hide()
        self.closed.emit()

    def close(self) -> bool:  # noqa: A003 - Qt API
        self.close_drawer()
        return True

    # -- geometry -----------------------------------------------------------
    def _reposition(self) -> None:
        parent = self._parent_widget
        if parent is None:
            return
        width = min(self._preferred_width, max(0, parent.width()))
        height = parent.height()
        self.setGeometry(parent.width() - width, 0, width, height)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self._parent_widget and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            if self._is_open or self.isVisible():
                self._reposition()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Escape:
            self.close_drawer()
            event.accept()
            return
        super().keyPressEvent(event)

    def _first_focusable(self) -> QWidget | None:
        for child in self._body.findChildren(QWidget):
            if child.isVisibleTo(self) and child.focusPolicy() != Qt.FocusPolicy.NoFocus:
                if hasattr(child, "isReadOnly") and child.isReadOnly():
                    continue
                return child
        return self.close_btn


__all__ = ["Drawer"]
