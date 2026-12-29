"""Path display field: filename with folder icon, full path in tooltip."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QWidget,
)

from ui.widgets import repolish


def reveal_in_explorer(path: str | Path) -> None:
    """Open the system file manager with ``path`` selected (or its folder)."""
    raw = str(path or "").strip()
    if not raw:
        return
    target = Path(raw).expanduser()
    try:
        if sys.platform == "win32":
            if target.exists():
                if target.is_dir():
                    subprocess.Popen(["explorer", str(target)])
                else:
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(str(target))])
            else:
                folder = target.parent if target.parent.exists() else Path.home()
                subprocess.Popen(["explorer", str(folder)])
            return
        folder = target if target.is_dir() else target.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    except Exception:
        # Opening the file manager is best-effort; never crash the UI for it.
        pass


class PathField(QFrame):
    """Shows *only* the filename (with a folder icon); full path lives in the
    tooltip and in the right-click "Reveal in Explorer" action.

    Signals
    -------
    browseRequested:
        Emitted when the user clicks the optional change button or
        double-clicks the field.
    """

    browseRequested = Signal()

    def __init__(
        self,
        path: str = "",
        parent: QWidget | None = None,
        *,
        change_text: str = "Change…",
        read_only: bool = False,
        empty_text: str = "No file selected",
        is_folder: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setProperty("pathField", True)
        if read_only:
            self.setProperty("readOnly", True)
        self._path = ""
        self._empty_text = empty_text
        self._is_folder = is_folder
        self._read_only = read_only

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 6, 4)
        layout.setSpacing(8)

        self.icon_label = QLabel(self)
        self.icon_label.setFixedSize(QSize(18, 18))
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style = self.style()
        icon = style.standardIcon(
            QStyle.StandardPixmap.SP_DirIcon
            if is_folder
            else QStyle.StandardPixmap.SP_FileIcon
        )
        self.icon_label.setPixmap(icon.pixmap(16, 16))
        self.icon_label.setAccessibleName("Folder" if is_folder else "File")
        layout.addWidget(self.icon_label)

        self.name_label = QLabel(self)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        layout.addWidget(self.name_label, 1)

        self.change_btn = QPushButton(change_text, self)
        self.change_btn.setProperty("variant", "link")
        self.change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.change_btn.clicked.connect(self.browseRequested.emit)
        layout.addWidget(self.change_btn, 0)
        if read_only or not change_text:
            self.change_btn.hide()

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.setToolTip("")
        self.set_path(path)

    # -- API ----------------------------------------------------------------
    def set_path(self, path: str | Path | None) -> None:
        self._path = str(path or "").strip()
        self._update_display()

    def path(self) -> str:
        return self._path

    def text(self) -> str:
        """Compatibility alias returning the full path."""
        return self._path

    def setText(self, path: str | Path | None) -> None:  # noqa: N802 - Qt naming
        """Compatibility alias for :meth:`set_path`."""
        self.set_path(path)

    def set_change_text(self, text: str) -> None:
        self.change_btn.setText(text)
        self.change_btn.setVisible(bool(text) and not self._read_only)

    def set_read_only(self, read_only: bool) -> None:
        self._read_only = read_only
        self.setProperty("readOnly", read_only)
        self.change_btn.setVisible(bool(self.change_btn.text()) and not read_only)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        self._update_display()

    def _display_name(self) -> str:
        if not self._path:
            return ""
        # Show only the file/folder name (works for both / and \ separators).
        try:
            name = Path(self._path).name
        except Exception:
            name = ""
        return name or self._path

    def _update_display(self) -> None:
        if self._path:
            self.setToolTip(self._path)
            self.name_label.setProperty("muted", False)
            self._elide()
        else:
            self.setToolTip("")
            self.name_label.setText(self._empty_text)
            self.name_label.setProperty("muted", True)
        repolish(self.name_label)

    def _elide(self) -> None:
        name = self._display_name()
        width = max(40, self.name_label.width())
        metrics = QFontMetrics(self.name_label.font())
        self.name_label.setText(metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, width))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if self._path:
            self._elide()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt API
        if not self._read_only:
            self.browseRequested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    # -- context menu -------------------------------------------------------
    def _show_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        reveal = menu.addAction("Reveal in Explorer")
        reveal.setEnabled(bool(self._path))
        reveal.triggered.connect(lambda: reveal_in_explorer(self._path))
        copy_action = menu.addAction("Copy full path")
        copy_action.setEnabled(bool(self._path))
        copy_action.triggered.connect(self._copy_path)
        if not self._read_only:
            menu.addSeparator()
            change = menu.addAction("Change…")
            change.triggered.connect(self.browseRequested.emit)
        menu.exec(self.mapToGlobal(pos))

    def _copy_path(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None and self._path:
            clipboard.setText(self._path)


__all__ = ["PathField", "reveal_in_explorer"]
