"""Dialog shown when a newer version is available."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.updates import UpdateInfo
from app.version import APP_NAME, __version__


class UpdateDialog(QDialog):
    """Offer to install the update or open the release page."""

    def __init__(
        self,
        info: UpdateInfo,
        can_install: bool,
        reason: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self.choice = "later"
        self.setWindowTitle("Update available")
        self.setModal(True)
        self.resize(560, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel(f"{APP_NAME} {info.version} is available")
        title.setStyleSheet("font-size: 17px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(QLabel(f"You are running {__version__}."))

        notes = QPlainTextEdit(info.notes or "See the release page for details.")
        notes.setReadOnly(True)
        layout.addWidget(notes, 1)

        if not can_install and reason:
            hint = QLabel(reason)
            hint.setWordWrap(True)
            hint.setProperty("muted", True)
            layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        later_btn = QPushButton("Later")
        open_btn = QPushButton("Open release page")
        install_btn = QPushButton("Download and install")
        install_btn.setProperty("accent", True)
        install_btn.setEnabled(can_install)
        buttons.addWidget(later_btn)
        buttons.addStretch(1)
        buttons.addWidget(open_btn)
        buttons.addWidget(install_btn)
        layout.addLayout(buttons)

        later_btn.clicked.connect(self.reject)
        open_btn.clicked.connect(self._open_release)
        install_btn.clicked.connect(self._install)
        self.install_btn = install_btn
        self.open_btn = open_btn

    def _open_release(self) -> None:
        self.choice = "open"
        self.accept()

    def _install(self) -> None:
        self.choice = "install"
        self.accept()
