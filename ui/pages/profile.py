"""Profile page: resume profiles, file selection and text extraction."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import database
from app.workers import TaskWorker
from src.db import init_db
from src.resume_parser import extract_text_from_pdf
from ui.app_state import AppState
from ui.widgets import make_button, repolish
from ui.widgets.card import Card
from ui.widgets.empty_state import EmptyState
from ui.widgets.path_field import PathField
from ui.widgets.status_chip import StatusChip


def _extract_resume(path: str, db_path: str, force_ocr: bool) -> tuple[str, str]:
    """Worker entrypoint: extract resume text using a thread-local DB connection."""
    conn = init_db(db_path)
    try:
        return extract_text_from_pdf(path, conn=conn, force_ocr=force_ocr)
    finally:
        conn.close()


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class ProfileCard(QFrame):
    """Selectable card for one saved resume profile (or the custom file)."""

    clicked = Signal()

    def __init__(
        self,
        title: str,
        subtitle: str,
        parent: QWidget | None = None,
        *,
        profile_id: int | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile_id = profile_id
        self.setProperty("profileCard", True)
        self.setProperty("selected", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"Resume profile: {title}")
        self.setToolTip(subtitle)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        self.dot = QLabel("●", self)
        self.dot.setFixedWidth(12)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)
        self.name_label = QLabel(title, self)
        self.name_label.setStyleSheet("font-weight: 600;")
        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setProperty("role", "meta")
        self.subtitle_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        text_layout.addWidget(self.name_label)
        text_layout.addWidget(self.subtitle_label)
        layout.addLayout(text_layout, 1)

        self._apply_selected_style()

    def set_selected(self, selected: bool) -> None:
        if bool(self.property("selected")) == selected:
            return
        self.setProperty("selected", selected)
        self._apply_selected_style()
        repolish(self)

    def _apply_selected_style(self) -> None:
        selected = bool(self.property("selected"))
        from ui import theme

        t = theme.tokens()
        self.dot.setStyleSheet(
            f"color: {t['accent'] if selected else t['muted']}; font-size: 12px;"
        )

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _PathEditCompat:
    """Adapts :class:`PathField` to the legacy ``QLineEdit``-style API."""

    def __init__(self, page: ProfilePage) -> None:
        self._page = page

    def setText(self, text: str) -> None:  # noqa: N802 - legacy API
        self._page.path_field.set_path(text)
        self._page._refresh_file_info()

    def text(self) -> str:
        return self._page.path_field.path()


class _ProfileComboCompat(QObject):
    """Presents the profile cards as the legacy combo-box API."""

    currentIndexChanged = Signal(int)

    def __init__(self, page: ProfilePage) -> None:
        super().__init__(page)
        self._page = page

    def count(self) -> int:
        return len(self._page._profile_cards)

    def currentData(self):  # noqa: N802 - legacy API
        return self._page._selected_profile_id()

    def currentIndex(self) -> int:
        selected = self._page._selected_profile_id()
        if selected is None:
            return 0
        for index, row in enumerate(self._page._profile_rows, start=1):
            if int(row["id"]) == selected:
                return index
        return 0

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - legacy API
        if index <= 0:
            return
        position = index - 1
        if 0 <= position < len(self._page._profile_rows):
            profile_id = int(self._page._profile_rows[position]["id"])
            self._page._select_profile_id(profile_id)
            self.currentIndexChanged.emit(index)

    def findData(self, data) -> int:  # noqa: N802 - legacy API
        if data is None:
            return 0
        for index, row in enumerate(self._page._profile_rows, start=1):
            if int(row["id"]) == int(data):
                return index
        return -1


class ProfilePage(QWidget):
    """Single place where the resume PDF is chosen and extracted."""

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self.setAcceptDrops(True)
        self._profile_rows: list[dict] = []
        self._profile_cards: list[ProfileCard] = []
        self._custom_card: ProfileCard | None = None
        self._path_edit_compat = _PathEditCompat(self)
        self._profile_combo_compat = _ProfileComboCompat(self)
        self._build_ui()
        self._connect()
        self._refresh_profiles()
        self._refresh_path()
        self._restore_extracted_text()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Profile", self)
        title.setProperty("role", "title")
        header.addWidget(title)
        header.addStretch(1)
        layout.addLayout(header)

        subtitle = QLabel(
            "Pick the resume used for every campaign, extract its text and keep a few saved profiles.",
            self,
        )
        subtitle.setProperty("role", "meta")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        columns = QHBoxLayout()
        columns.setSpacing(16)

        # -- left column ----------------------------------------------------
        left = QWidget(self)
        left.setMinimumWidth(330)
        left.setMaximumWidth(420)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(16)

        self.profiles_card = Card("Resume profiles", left)
        self.save_profile_btn = make_button(
            "Save as profile…",
            "ghost",
            tooltip="Save the current resume file under a profile name",
            accessible_name="Save current resume as profile",
        )
        self.profiles_card.add_action(self.save_profile_btn)
        self.profiles_container = QWidget(self.profiles_card.body)
        self.profiles_layout = QVBoxLayout(self.profiles_container)
        self.profiles_layout.setContentsMargins(0, 0, 0, 0)
        self.profiles_layout.setSpacing(8)
        self.profiles_card.add_widget(self.profiles_container)
        self.profiles_empty = QLabel(
            "No saved profiles yet. Choose a PDF, then save it as a profile for quick switching.",
            self.profiles_card.body,
        )
        self.profiles_empty.setProperty("muted", True)
        self.profiles_empty.setWordWrap(True)
        self.profiles_card.add_widget(self.profiles_empty)
        profile_actions = QHBoxLayout()
        profile_actions.setContentsMargins(0, 0, 0, 0)
        profile_actions.addStretch(1)
        self.delete_profile_btn = make_button(
            "Delete profile",
            "danger",
            tooltip="Delete the selected saved profile (the PDF is not touched)",
        )
        self.delete_profile_btn.setEnabled(False)
        profile_actions.addWidget(self.delete_profile_btn)
        self.profiles_card.add_layout(profile_actions)
        left_layout.addWidget(self.profiles_card)

        self.file_card = Card("Selected file", left)
        file_body = QVBoxLayout()
        file_body.setContentsMargins(0, 0, 0, 0)
        file_body.setSpacing(10)
        self.path_field = PathField("", self.file_card.body, change_text="Choose PDF…")
        self.path_field.setAccessibleName("Resume PDF file")
        file_body.addWidget(self.path_field)
        self.file_info_label = QLabel("", self.file_card.body)
        self.file_info_label.setProperty("role", "meta")
        self.file_info_label.setWordWrap(True)
        file_body.addWidget(self.file_info_label)
        self.status_label = QLabel("Choose a resume PDF and extract its text.", self.file_card.body)
        self.status_label.setProperty("muted", True)
        self.status_label.setWordWrap(True)
        file_body.addWidget(self.status_label)
        self.file_card.add_layout(file_body)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.extract_btn = make_button(
            "Extract text",
            "primary",
            tooltip="Extract resume text; results are cached by file hash",
        )
        self.advanced_btn = QPushButton("Advanced ▸", self.file_card.body)
        self.advanced_btn.setProperty("variant", "ghost")
        self.advanced_btn.setCheckable(True)
        self.advanced_btn.setToolTip("Show advanced extraction options")
        self.advanced_btn.setAccessibleName("Toggle advanced extraction options")
        actions.addWidget(self.extract_btn)
        actions.addWidget(self.advanced_btn)
        actions.addStretch(1)
        self.file_card.add_layout(actions)

        self.advanced_panel = QWidget(self.file_card.body)
        advanced_layout = QVBoxLayout(self.advanced_panel)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(4)
        self.force_ocr = QCheckBox("Force OCR (bypass cache)", self.advanced_panel)
        self.force_ocr.setToolTip(
            "Ignore the cached resume text and run Tesseract OCR again."
        )
        advanced_layout.addWidget(self.force_ocr)
        ocr_hint = QLabel(
            "Use this when the extracted text looks wrong. OCR can take a while.",
            self.advanced_panel,
        )
        ocr_hint.setProperty("role", "meta")
        ocr_hint.setWordWrap(True)
        advanced_layout.addWidget(ocr_hint)
        self.advanced_panel.setVisible(False)
        self.file_card.add_widget(self.advanced_panel)
        left_layout.addWidget(self.file_card)
        left_layout.addStretch(1)

        columns.addWidget(left)

        # -- right column ---------------------------------------------------
        self.text_card = Card("Extracted text", self)
        self.word_count_chip = StatusChip("0 words", neutral=True, parent=self.text_card)
        self.word_count_chip.setAccessibleName("Extracted word count")
        self.text_card.add_action(self.word_count_chip)

        self.text_stack = QStackedWidget(self.text_card.body)
        self.text_view = QPlainTextEdit(self.text_stack)
        self.text_view.setReadOnly(True)
        self.text_view.setPlaceholderText("Extracted resume text will appear here…")
        self.text_view.setAccessibleName("Extracted resume text")
        self.text_stack.addWidget(self.text_view)

        self.text_empty = EmptyState(
            "No extracted text yet",
            "Extract your resume to preview the text Gemini will use.",
            icon="▤",
            action_text="Extract text",
            on_action=self._extract,
            parent=self.text_stack,
            action_variant="secondary",
        )
        self.text_stack.addWidget(self.text_empty)
        self.text_stack.setCurrentWidget(self.text_empty)
        self.text_card.add_widget(self.text_stack, 1)
        columns.addWidget(self.text_card, 1)

        layout.addLayout(columns, 1)

    def _connect(self) -> None:
        self.extract_btn.clicked.connect(self._extract)
        self.path_field.browseRequested.connect(self._browse)
        self.save_profile_btn.clicked.connect(self._save_profile)
        self.delete_profile_btn.clicked.connect(self._delete_profile)
        self.advanced_btn.toggled.connect(self._toggle_advanced)
        self.state.settingChanged.connect(self._on_setting_changed)

    # -- compatibility adapters --------------------------------------------
    @property
    def path_edit(self) -> _PathEditCompat:
        """Legacy-style editable path control backed by the PathField."""
        return self._path_edit_compat

    @property
    def profile_combo(self) -> _ProfileComboCompat:
        """Legacy-style combo view over the selectable profile cards."""
        return self._profile_combo_compat

    # -- state ------------------------------------------------------------
    def _toggle_advanced(self, checked: bool) -> None:
        self.advanced_panel.setVisible(checked)
        self.advanced_btn.setText("Advanced ▾" if checked else "Advanced ▸")

    def _refresh_path(self) -> None:
        path = self.context.settings.resume_path
        self.path_field.set_path(path)
        self._refresh_file_info()

    def _refresh_file_info(self) -> None:
        raw = self.path_field.path()
        if not raw:
            self.file_info_label.setText("No resume selected. Choose a PDF file to get started.")
            return
        path = Path(raw)
        if not path.exists():
            self.file_info_label.setText(f"File not found: {raw}")
            return
        try:
            stat = path.stat()
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
            self.file_info_label.setText(
                f"{_human_size(stat.st_size)} · modified {modified} · {path.parent}"
            )
        except OSError:
            self.file_info_label.setText(raw)

    def _restore_extracted_text(self) -> None:
        text = self.context.resume_text
        if not text:
            try:
                text = self._cached_text()
            except Exception:
                text = ""
        if text:
            self.text_view.setPlainText(text)
            self.text_stack.setCurrentWidget(self.text_view)
            self._update_word_count(text)

    def _cached_text(self) -> str:
        """Read cached resume text for the current file, if any."""
        raw = self.context.settings.resume_path
        if not raw or not Path(raw).exists():
            return ""
        import hashlib

        from src.db import get_cached_resume

        digest = hashlib.sha256(Path(raw).read_bytes()).hexdigest()
        conn = self.context.applications()
        row = get_cached_resume(conn, digest)
        if not row:
            return ""
        if not self.context.resume_method:
            self.context.resume_method = str(row.get("extraction_method") or "")
        return str(row.get("extracted_text") or "")

    def _update_word_count(self, text: str) -> None:
        words = len(text.split())
        self.word_count_chip.setText(f"{words:,} {'word' if words == 1 else 'words'}")

    # -- profiles ---------------------------------------------------------
    def _refresh_profiles(self) -> None:
        try:
            self._profile_rows = database.list_resume_profiles(self.context.history)
        except Exception:
            self._profile_rows = []
        self._rebuild_profile_cards()

    def _rebuild_profile_cards(self) -> None:
        for card in self._profile_cards:
            card.setParent(None)
            card.deleteLater()
        self._profile_cards = []
        self._custom_card = None

        current_path = self.context.settings.resume_path
        custom_subtitle = Path(current_path).name if current_path else "No file selected"
        self._custom_card = ProfileCard(
            "Custom file", custom_subtitle, self.profiles_container, profile_id=None
        )
        self._custom_card.clicked.connect(lambda: self._select_profile_id(None))
        self.profiles_layout.addWidget(self._custom_card)
        self._profile_cards.append(self._custom_card)

        for row in self._profile_rows:
            card = ProfileCard(
                str(row.get("name") or "Profile"),
                Path(str(row.get("path") or "")).name or str(row.get("path") or ""),
                self.profiles_container,
                profile_id=int(row["id"]),
            )
            card.setToolTip(str(row.get("path") or ""))
            card.clicked.connect(
                lambda profile_id=int(row["id"]): self._select_profile_id(profile_id)
            )
            self.profiles_layout.addWidget(card)
            self._profile_cards.append(card)

        self.profiles_empty.setVisible(not self._profile_rows)
        self._sync_selected_profile()

    def _selected_profile_id(self) -> int | None:
        current_path = self.context.settings.resume_path
        for row in self._profile_rows:
            if str(row.get("path") or "") == current_path:
                return int(row["id"])
        return None

    def _sync_selected_profile(self) -> None:
        selected_id = self._selected_profile_id()
        for card in self._profile_cards:
            card.set_selected(card.profile_id == selected_id and selected_id is not None)
        if self._custom_card is not None:
            self._custom_card.set_selected(selected_id is None)
            current = self.context.settings.resume_path
            self._custom_card.subtitle_label.setText(
                Path(current).name if current else "No file selected"
            )
        has_profile = selected_id is not None
        self.delete_profile_btn.setEnabled(has_profile)

    def _select_profile_id(self, profile_id: int | None) -> None:
        if profile_id is None:
            return
        for row in self._profile_rows:
            if int(row["id"]) == int(profile_id):
                path = str(row.get("path") or "")
                self.path_field.set_path(path)
                self.state.update_setting("resume_path", path)
                self._refresh_file_info()
                self._sync_selected_profile()
                return

    def _save_profile(self) -> None:
        path = self.context.settings.resume_path.strip()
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
        profile_id = self._selected_profile_id()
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
        if name == "resume_path":
            self.path_field.set_path(self.context.settings.resume_path)
            self._refresh_file_info()
            self._sync_selected_profile()

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._pdf_from_mime(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        path = self._pdf_from_mime(event.mimeData())
        if path:
            self.set_path(path)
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

    # -- path selection ---------------------------------------------------
    def set_path(self, path: str, *, commit: bool = True) -> None:
        self.path_field.set_path(path)
        self._refresh_file_info()
        if commit:
            self._path_committed()

    def _path_committed(self) -> None:
        path = self.path_field.path().strip()
        self.state.update_setting("resume_path", path)
        self._sync_selected_profile()

    def _browse(self) -> None:
        start = self.path_field.path() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Select resume PDF", start, "PDF files (*.pdf)"
        )
        if path:
            self.set_path(path)

    # -- extraction -------------------------------------------------------
    def _extract(self) -> None:
        raw = self.path_field.path().strip()
        if not raw:
            QMessageBox.warning(self, "Resume", "Please choose a resume PDF first.")
            return
        if not Path(raw).exists():
            QMessageBox.warning(self, "Resume", f"File not found:\n{raw}")
            return

        self.extract_btn.setEnabled(False)
        self.status_label.setText("Extracting resume text… (OCR can take a while)")
        worker = TaskWorker(
            _extract_resume, raw, self.context.settings.db_path, self.force_ocr.isChecked()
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
        self.text_stack.setCurrentWidget(self.text_view)
        self._update_word_count(text)
        self.status_label.setText(
            f"Extracted {len(text):,} characters using {method}. "
            "The text is cached for the next run."
        )
        self.state.notify_data_changed()

    def _on_error(self, message: str) -> None:
        self.status_label.setText("Extraction failed.")
        QMessageBox.critical(self, "Resume extraction failed", message)


__all__ = ["ProfileCard", "ProfilePage", "_extract_resume"]
