"""Resume tab: pick a PDF, extract its text, and inspect the result."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app import database
from app.context import AppContext
from app.workers import TaskWorker
from src.db import init_db
from src.resume_parser import extract_text_from_pdf


def _extract_resume(path: str, db_path: str, force_ocr: bool) -> tuple[str, str]:
    """Worker entrypoint: extract resume text using a thread-local DB connection."""
    conn = init_db(db_path)
    try:
        return extract_text_from_pdf(path, conn=conn, force_ocr=force_ocr)
    finally:
        conn.close()


class ResumeTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.setAcceptDrops(True)
        self._build_ui()
        self._connect()
        self._refresh_path()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        file_group = QGroupBox("Resume PDF")
        file_layout = QVBoxLayout(file_group)

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Path to your resume PDF")
        self.browse_btn = QPushButton("Browse…")
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_btn)
        file_layout.addLayout(row)

        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile:"))
        self.profile_combo = QComboBox()
        self.profile_combo.setToolTip("Switch between saved resume files")
        self.save_profile_btn = QPushButton("Save as profile…")
        self.delete_profile_btn = QPushButton("Delete profile")
        self.delete_profile_btn.setProperty("danger", True)
        profile_row.addWidget(self.profile_combo, 1)
        profile_row.addWidget(self.save_profile_btn)
        profile_row.addWidget(self.delete_profile_btn)
        file_layout.addLayout(profile_row)

        controls = QHBoxLayout()
        self.force_ocr = QCheckBox("Force OCR (bypass cache)")
        self.force_ocr.setToolTip("Ignore the cached resume text and run Tesseract OCR again.")
        self.extract_btn = QPushButton("Extract text")
        self.extract_btn.setProperty("accent", True)
        self.extract_btn.setToolTip("Extract resume text; results are cached by file hash.")
        controls.addWidget(self.force_ocr)
        controls.addStretch(1)
        controls.addWidget(self.extract_btn)
        file_layout.addLayout(controls)

        self.status_label = QLabel("Choose a resume PDF and extract its text.")
        self.status_label.setProperty("muted", True)
        self.status_label.setWordWrap(True)
        file_layout.addWidget(self.status_label)

        layout.addWidget(file_group)

        text_group = QGroupBox("Extracted text")
        text_layout = QVBoxLayout(text_group)
        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setPlaceholderText("Extracted resume text will appear here…")
        text_layout.addWidget(self.text_view)
        layout.addWidget(text_group, 1)

    def _connect(self) -> None:
        self.browse_btn.clicked.connect(self._browse)
        self.extract_btn.clicked.connect(self._extract)
        self.path_edit.editingFinished.connect(self._path_committed)
        self.profile_combo.currentIndexChanged.connect(self._profile_selected)
        self.save_profile_btn.clicked.connect(self._save_profile)
        self.delete_profile_btn.clicked.connect(self._delete_profile)
        self.context.settingChanged.connect(self._on_setting_changed)

    # -- state ------------------------------------------------------------
    def _refresh_path(self) -> None:
        self.path_edit.setText(self.context.settings.resume_path)
        self._refresh_profiles()

    def _refresh_profiles(self) -> None:
        self.profile_combo.blockSignals(True)
        try:
            self.profile_combo.clear()
            self.profile_combo.addItem("Custom path", None)
            for profile in database.list_resume_profiles(self.context.history):
                self.profile_combo.addItem(profile["name"], profile["id"])
            self._sync_profile_selection()
        finally:
            self.profile_combo.blockSignals(False)

    def _sync_profile_selection(self) -> None:
        current = self.path_edit.text().strip()
        profiles = {
            profile["id"]: profile["path"]
            for profile in database.list_resume_profiles(self.context.history)
        }
        for index in range(self.profile_combo.count()):
            profile_id = self.profile_combo.itemData(index)
            if profile_id is not None and profiles.get(profile_id) == current:
                self.profile_combo.setCurrentIndex(index)
                return
        self.profile_combo.setCurrentIndex(0)

    def _profile_selected(self) -> None:
        profile_id = self.profile_combo.currentData()
        if profile_id is None:
            return
        for profile in database.list_resume_profiles(self.context.history):
            if profile["id"] == profile_id:
                self.path_edit.setText(profile["path"])
                self.context.update_setting("resume_path", profile["path"])
                return

    def _save_profile(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Resume profile", "Choose a resume PDF first.")
            return
        name, accepted = QInputDialog.getText(
            self, "Save resume profile", "Profile name:", text=Path(path).stem
        )
        if not accepted or not name.strip():
            return
        database.save_resume_profile(self.context.history, name.strip(), path)
        self._refresh_profiles()

    def _delete_profile(self) -> None:
        profile_id = self.profile_combo.currentData()
        if profile_id is None:
            QMessageBox.information(self, "Resume profile", "Select a saved profile first.")
            return
        answer = QMessageBox.question(
            self, "Delete resume profile", "Delete the selected profile? The PDF is not touched."
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        database.delete_resume_profile(self.context.history, int(profile_id))
        self._refresh_profiles()

    def _on_setting_changed(self, name: str) -> None:
        if name == "resume_path" and self.path_edit.text() != self.context.settings.resume_path:
            self.path_edit.setText(self.context.settings.resume_path)
            self.profile_combo.blockSignals(True)
            self._sync_profile_selection()
            self.profile_combo.blockSignals(False)

    def _path_committed(self) -> None:
        self.context.update_setting("resume_path", self.path_edit.text().strip())
        self.profile_combo.blockSignals(True)
        self._sync_profile_selection()
        self.profile_combo.blockSignals(False)

    # -- actions ----------------------------------------------------------
    def _browse(self) -> None:
        start = self.path_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select resume PDF", start, "PDF files (*.pdf)")
        if path:
            self.path_edit.setText(path)
            self._path_committed()

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._pdf_from_mime(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        path = self._pdf_from_mime(event.mimeData())
        if path:
            self.path_edit.setText(path)
            self._path_committed()
            event.acceptProposedAction()

    @staticmethod
    def _pdf_from_mime(mime) -> str | None:
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            path = url.toLocalFile()
            if path and path.lower().endswith(".pdf"):
                return path
        return None

    def _extract(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Resume", "Please choose a resume PDF first.")
            return
        if not Path(path).exists():
            QMessageBox.warning(self, "Resume", f"File not found:\n{path}")
            return

        self.extract_btn.setEnabled(False)
        self.status_label.setText("Extracting resume text… (OCR can take a while)")

        worker = TaskWorker(
            _extract_resume, path, self.context.settings.db_path, self.force_ocr.isChecked()
        )
        worker.signals.result.connect(self._on_extracted)
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(lambda: self.extract_btn.setEnabled(True))
        QThreadPool.globalInstance().start(worker)

    def _on_extracted(self, result: object) -> None:
        from typing import cast

        text, method = cast(tuple[str, str], result)
        self.context.resume_text = text
        self.context.resume_method = method
        self.text_view.setPlainText(text)
        self.status_label.setText(
            f"Extracted {len(text):,} characters using {method}. "
            "The text is cached for the next run."
        )

    def _on_error(self, message: str) -> None:
        self.status_label.setText("Extraction failed.")
        QMessageBox.critical(self, "Resume extraction failed", message)
