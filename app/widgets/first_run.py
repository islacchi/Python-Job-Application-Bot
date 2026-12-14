"""First-run onboarding dialog."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app import credentials, database, paths
from app.context import AppContext


class FirstRunDialog(QDialog):
    """Collect the essential paths and credentials on first launch."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.setWindowTitle("Welcome to Job Apply Bot")
        self.setModal(True)
        self.resize(680, 460)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(12)

        title = QLabel("Let's get you set up")
        title.setStyleSheet("font-size: 20px; font-weight: 700;")
        layout.addWidget(title)
        intro = QLabel(
            "Point the app at your resume PDF and jobs CSV, and add your Gemini API key. "
            "Everything can be changed later in Settings."
        )
        intro.setWordWrap(True)
        intro.setProperty("muted", True)
        layout.addWidget(intro)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        settings = self.context.settings

        self.resume_edit = QLineEdit(settings.resume_path)
        self.resume_btn = QPushButton("Browse…")
        form.addRow("Resume PDF:", self._with_button(self.resume_edit, self.resume_btn))

        self.csv_edit = QLineEdit(settings.csv_path)
        self.csv_btn = QPushButton("Browse…")
        form.addRow("Jobs CSV:", self._with_button(self.csv_edit, self.csv_btn))

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("GEMINI_API_KEY")
        form.addRow("Gemini API key:", self.api_key_edit)

        self.gmail_edit = QLineEdit()
        self.gmail_edit.setPlaceholderText("you@gmail.com (optional)")
        form.addRow("Gmail address:", self.gmail_edit)

        self.gmail_password_edit = QLineEdit()
        self.gmail_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gmail_password_edit.setPlaceholderText("Gmail App Password (optional)")
        form.addRow("Gmail app password:", self.gmail_password_edit)
        layout.addLayout(form)

        storage = credentials.backend_name() or "the .env file"
        note = QLabel(f"Credentials are stored in {storage}.")
        note.setProperty("muted", True)
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        self.skip_btn = QPushButton("Skip for now")
        self.save_btn = QPushButton("Save and continue")
        self.save_btn.setProperty("accent", True)
        self.save_btn.setDefault(True)
        buttons.addWidget(self.skip_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

        self.resume_btn.clicked.connect(lambda: self._browse(self.resume_edit, "PDF files (*.pdf)"))
        self.csv_btn.clicked.connect(lambda: self._browse(self.csv_edit, "CSV files (*.csv)"))
        self.save_btn.clicked.connect(self._save)
        self.skip_btn.clicked.connect(self._skip)

    @staticmethod
    def _with_button(edit: QLineEdit, button: QPushButton) -> QWidget:
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(edit, 1)
        row.addWidget(button)
        return container

    def _browse(self, target: QLineEdit, file_filter: str) -> None:
        start = target.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select file", start, file_filter)
        if path:
            target.setText(path)

    def _mark_onboarded(self) -> None:
        database.set_setting(self.context.history, "app.onboarded", "1")

    def _save(self) -> None:
        resume = self.resume_edit.text().strip()
        csv_path = self.csv_edit.text().strip()
        if not resume or not csv_path:
            QMessageBox.warning(self, "Setup", "Resume PDF and jobs CSV are required.")
            return
        self.context.update_setting("resume_path", resume)
        self.context.update_setting("csv_path", csv_path)
        updates = {
            "GEMINI_API_KEY": self.api_key_edit.text().strip(),
            "GMAIL_ADDRESS": self.gmail_edit.text().strip(),
            "GMAIL_APP_PASSWORD": self.gmail_password_edit.text().strip(),
        }
        if any(updates.values()):
            try:
                credentials.persist_credentials(updates, paths.env_file_path())
            except OSError as exc:
                QMessageBox.critical(self, "Setup", f"Could not save credentials:\n{exc}")
                return
        self._mark_onboarded()
        self.accept()

    def _skip(self) -> None:
        self._mark_onboarded()
        self.reject()
