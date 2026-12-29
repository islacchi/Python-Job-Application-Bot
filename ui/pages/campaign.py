"""Campaign page: configure a batch run (left) and follow it live (right)."""

from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import database, paths
from app.widgets.draft_dialog import DraftDialog
from app.workers import BatchWorker
from src.batch import JobOutcome, RunOptions, RunSummary, load_jobs
from src.llm_matcher import LENGTH_CHOICES, RECOMMENDED_MODEL, TONE_CHOICES
from ui import theme as ui_theme
from ui.app_state import AppState
from ui.widgets import make_button
from ui.widgets.card import Card
from ui.widgets.empty_state import EmptyState
from ui.widgets.path_field import PathField
from ui.widgets.segmented import SegmentedControl
from ui.widgets.stat_tile import StatTile
from ui.widgets.status_chip import StatusChip

MAX_LOG_BLOCKS = 2000

MODEL_CHOICES = [
    RECOMMENDED_MODEL,
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]

DELIVERY_OPTIONS = [
    ("Auto", "auto"),
    ("Gmail API", "gmail_api"),
    ("SMTP", "smtp"),
]


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _labeled_caption(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setProperty("fieldLabel", True)
    return label


class _ModelEditCompat:
    """Adapts the editable model combo box to the legacy line-edit API."""

    def __init__(self, combo: QComboBox) -> None:
        self._combo = combo

    def text(self) -> str:
        return self._combo.currentText()

    def setText(self, text: str) -> None:  # noqa: N802 - legacy API
        self._combo.setCurrentText(text)


class CampaignPage(QWidget):
    """Two-column campaign setup and live run monitor."""

    scheduleRequested = Signal(object)
    navigateRequested = Signal(str)

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self._model_edit_compat: _ModelEditCompat | None = None
        self._worker: BatchWorker | None = None
        self._run_id: int | None = None
        self._send_mode = False
        self._counts = {"evaluated": 0, "sent": 0, "dry_run": 0, "skipped": 0}
        self._elapsed = QElapsedTimer()
        self._last_total = 0
        self._last_index = 0
        self._syncing = False
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._build_ui()
        self._model_edit_compat = _ModelEditCompat(self.model_combo)
        self._connect()
        self._sync_from_settings()
        self._refresh_source()

    # -- compatibility views ----------------------------------------------
    @property
    def resume_edit(self) -> PathField:
        """Read-only legacy view of the resume path source."""
        return self.resume_path_field

    @property
    def csv_edit(self) -> PathField:
        """Read-only legacy view of the jobs CSV path source."""
        return self.jobs_path_field

    @property
    def model_edit(self) -> _ModelEditCompat:
        """Legacy line-edit style view over the model combo box."""
        assert self._model_edit_compat is not None
        return self._model_edit_compat

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(24, 24, 24, 24)
        page_layout.setSpacing(16)

        title = QLabel("Campaign", self)
        title.setProperty("role", "title")
        page_layout.addWidget(title)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(8)

        # -- left: setup ----------------------------------------------------
        left = QWidget(splitter)
        left.setMinimumWidth(360)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        setup_label = QLabel("Setup", left)
        setup_label.setProperty("role", "section")
        left_layout.addWidget(setup_label)

        scroll = QScrollArea(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_content = QWidget(scroll)
        scroll_content.setMinimumWidth(340)
        content_layout = QVBoxLayout(scroll_content)
        content_layout.setContentsMargins(0, 0, 8, 0)
        content_layout.setSpacing(16)

        # Source ------------------------------------------------------------
        self.source_card = Card("Source", scroll_content)
        source_body = QVBoxLayout()
        source_body.setContentsMargins(0, 0, 0, 0)
        source_body.setSpacing(10)
        self.source_summary_label = QLabel("", self.source_card.body)
        self.source_summary_label.setStyleSheet("font-weight: 600;")
        self.source_summary_label.setWordWrap(True)
        self.source_summary_label.setToolTip(
            "The resume and jobs CSV are managed on their own pages."
        )
        source_body.addWidget(self.source_summary_label)

        resume_row = QHBoxLayout()
        resume_row.setContentsMargins(0, 0, 0, 0)
        resume_row.setSpacing(6)
        self.resume_path_field = PathField(
            "", self.source_card.body, change_text="", read_only=True
        )
        self.resume_path_field.setAccessibleName("Resume file used for the campaign")
        resume_row.addWidget(self.resume_path_field, 1)
        self.change_resume_btn = make_button(
            "Change", "link", accessible_name="Change resume on the Profile page"
        )
        resume_row.addWidget(self.change_resume_btn)
        source_body.addLayout(resume_row)

        jobs_row = QHBoxLayout()
        jobs_row.setContentsMargins(0, 0, 0, 0)
        jobs_row.setSpacing(6)
        self.jobs_path_field = PathField(
            "", self.source_card.body, change_text="", read_only=True
        )
        self.jobs_path_field.setAccessibleName("Jobs CSV used for the campaign")
        jobs_row.addWidget(self.jobs_path_field, 1)
        self.change_jobs_btn = make_button(
            "Change", "link", accessible_name="Change jobs CSV on the Jobs page"
        )
        jobs_row.addWidget(self.change_jobs_btn)
        source_body.addLayout(jobs_row)
        self.source_card.add_layout(source_body)
        content_layout.addWidget(self.source_card)

        # Matching ----------------------------------------------------------
        self.matching_card = Card("Matching", scroll_content)
        matching_layout = QVBoxLayout()
        matching_layout.setContentsMargins(0, 0, 0, 0)
        matching_layout.setSpacing(10)
        matching_layout.addWidget(_labeled_caption("Gemini model", self.matching_card.body))
        self.model_combo = QComboBox(self.matching_card.body)
        self.model_combo.setEditable(True)
        self.model_combo.addItems(MODEL_CHOICES)
        self.model_combo.setAccessibleName("Gemini model")
        self.model_combo.setToolTip(
            "Model used to score jobs and draft emails. You can type another model name."
        )
        matching_layout.addWidget(self.model_combo)
        self.min_score_hint = QLabel("", self.matching_card.body)
        self.min_score_hint.setProperty("role", "meta")
        self.min_score_hint.setWordWrap(True)
        matching_grid = QGridLayout()
        matching_grid.setContentsMargins(0, 0, 0, 0)
        matching_grid.setHorizontalSpacing(12)
        matching_grid.setVerticalSpacing(4)
        self.min_score_caption = _labeled_caption("Min fit score", self.matching_card.body)
        matching_grid.addWidget(self.min_score_caption, 0, 0)
        matching_grid.addWidget(self.min_score_hint, 0, 1)
        self.score_spin = QSpinBox(self.matching_card.body)
        self.score_spin.setRange(1, 100)
        self.score_spin.setAccessibleName("Minimum fit score")
        self.score_spin.setToolTip("Jobs scoring below this are skipped.")
        self.score_spin.setMaximumWidth(110)
        matching_grid.addWidget(self.score_spin, 1, 0, Qt.AlignmentFlag.AlignLeft)
        matching_grid.setColumnStretch(1, 1)
        matching_layout.addLayout(matching_grid)
        self.matching_card.add_layout(matching_layout)
        content_layout.addWidget(self.matching_card)

        # Sending -----------------------------------------------------------
        self.sending_card = Card("Sending", scroll_content)
        sending_layout = QVBoxLayout()
        sending_layout.setContentsMargins(0, 0, 0, 0)
        sending_layout.setSpacing(12)

        sending_layout.addWidget(_labeled_caption("Email mode", self.sending_card.body))
        self.mode_segmented = SegmentedControl(
            [("Dry run", False), ("Send emails", True)],
            self.sending_card.body,
            accessible_name="Email mode",
            current=False,
        )
        sending_layout.addWidget(self.mode_segmented, 0, Qt.AlignmentFlag.AlignLeft)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.delivery_combo = QComboBox(self.sending_card.body)
        for label, value in (("Auto", "auto"), ("Gmail API", "gmail_api"), ("SMTP", "smtp")):
            self.delivery_combo.addItem(label, value)
        self.delivery_combo.setToolTip(
            "Auto uses the Gmail API when connected, otherwise SMTP (Gmail address + App Password)."
        )
        self.delivery_combo.setAccessibleName("Email delivery method")

        self.delay_spin = QSpinBox(self.sending_card.body)
        self.delay_spin.setRange(0, 600)
        self.delay_spin.setSuffix(" s")
        self.delay_spin.setToolTip("Pause between sends to avoid Gmail rate limits.")
        self.delay_spin.setAccessibleName("Delay between emails in seconds")

        self.cap_spin = QSpinBox(self.sending_card.body)
        self.cap_spin.setRange(0, 1000)
        self.cap_spin.setSpecialValueText("Unlimited")
        self.cap_spin.setToolTip("Stop sending after this many emails today (0 = unlimited).")
        self.cap_spin.setAccessibleName("Daily send cap")

        self.workers_spin = QSpinBox(self.sending_card.body)
        self.workers_spin.setRange(1, 5)
        self.workers_spin.setToolTip(
            "Concurrent Gemini evaluations. Higher is faster but uses more rate limit."
        )
        self.workers_spin.setAccessibleName("Evaluation workers")

        self.tone_combo = QComboBox(self.sending_card.body)
        for key in TONE_CHOICES:
            self.tone_combo.addItem(key.title(), key)
        self.tone_combo.setAccessibleName("Cover letter tone")

        self.length_combo = QComboBox(self.sending_card.body)
        for key, words in LENGTH_CHOICES.items():
            self.length_combo.addItem(f"{key.title()} (≤{words} words)", key)
        self.length_combo.setAccessibleName("Cover letter length")

        grid.addWidget(
            self._labeled("Delivery", self.delivery_combo), 0, 0
        )
        grid.addWidget(self._labeled("Delay between emails", self.delay_spin), 0, 1)
        grid.addWidget(self._labeled("Daily send cap", self.cap_spin), 1, 0)
        grid.addWidget(self._labeled("Eval workers", self.workers_spin), 1, 1)
        grid.addWidget(self._labeled("Cover tone", self.tone_combo), 2, 0)
        grid.addWidget(self._labeled("Length", self.length_combo), 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        sending_layout.addLayout(grid)

        self.review_check = QCheckBox("Review each draft before sending", self.sending_card.body)
        self.review_check.setToolTip(
            "Open each qualifying draft for approval before it is sent."
        )
        sending_layout.addWidget(self.review_check)

        self.sending_card.add_layout(sending_layout)
        content_layout.addWidget(self.sending_card)
        content_layout.addStretch(1)

        scroll.setWidget(scroll_content)
        left_layout.addWidget(scroll, 1)

        # Sticky footer -----------------------------------------------------
        footer = QFrame(left)
        footer.setProperty("card", True)
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.setSpacing(8)
        self.start_btn = make_button(
            "Start", "primary", tooltip="Start the campaign in the background (Ctrl+Enter)"
        )
        self.stop_btn = make_button(
            "Stop",
            "danger",
            tooltip="Stop after the current job (Ctrl+.)",
        )
        self.stop_btn.setEnabled(False)
        self.schedule_btn = make_button(
            "Schedule…", "ghost", tooltip="Queue this campaign for a later time"
        )
        footer_layout.addWidget(self.start_btn)
        footer_layout.addWidget(self.stop_btn)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.schedule_btn)
        left_layout.addWidget(footer)
        splitter.addWidget(left)

        # -- right: live run ------------------------------------------------
        right = QWidget(splitter)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        live_label = QLabel("Live run", right)
        live_label.setProperty("role", "section")
        right_layout.addWidget(live_label)

        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(0, 0, 0, 0)
        stats_row.setSpacing(12)
        self.evaluated_stat = StatTile("Evaluated", 0, right)
        self.sent_stat = StatTile("Sent", 0, right)
        self.dry_stat = StatTile("Dry-run", 0, right)
        self.skipped_stat = StatTile("Skipped", 0, right)
        for tile in (self.evaluated_stat, self.sent_stat, self.dry_stat, self.skipped_stat):
            stats_row.addWidget(tile, 1)
        right_layout.addLayout(stats_row)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(10)
        self.progress = QProgressBar(right)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Campaign progress")
        progress_row.addWidget(self.progress, 1)
        self.elapsed_label = QLabel("Elapsed 00:00", right)
        self.elapsed_label.setProperty("role", "meta")
        self.eta_label = QLabel("ETA —", right)
        self.eta_label.setProperty("role", "meta")
        self.progress_label = QLabel("", right)
        self.progress_label.setProperty("role", "meta")
        progress_row.addWidget(self.progress_label)
        progress_row.addWidget(self.elapsed_label)
        progress_row.addWidget(self.eta_label)
        right_layout.addLayout(progress_row)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)
        self.status_label = QLabel("Ready.", right)
        self.status_label.setProperty("role", "meta")
        self.status_label.setWordWrap(True)
        status_row.addWidget(self.status_label, 1)
        self.current_label = QLabel("", right)
        self.current_label.setProperty("role", "meta")
        self.current_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        status_row.addWidget(self.current_label, 0)
        right_layout.addLayout(status_row)

        # Results -----------------------------------------------------------
        self.results_card = Card("Results", right)
        self.outcome_table = QTableWidget(0, 4, self.results_card.body)
        self.outcome_table.setHorizontalHeaderLabels(["Company", "Role", "Score", "Status"])
        self.outcome_table.verticalHeader().setVisible(False)
        self.outcome_table.verticalHeader().setDefaultSectionSize(34)
        self.outcome_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.outcome_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.outcome_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.outcome_table.setShowGrid(False)
        self.outcome_table.setAlternatingRowColors(True)
        self.outcome_table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.outcome_table.setAccessibleName("Campaign results")
        header = self.outcome_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setHighlightSections(False)

        results_page = QWidget(self.results_card.body)
        results_page_layout = QVBoxLayout(results_page)
        results_page_layout.setContentsMargins(0, 0, 0, 0)
        results_page_layout.addWidget(self.outcome_table)

        self.results_empty = EmptyState(
            "No results yet",
            "Run a campaign to see each job's score and status here.",
            icon="▷",
            action_text="Start campaign",
            on_action=self.start_run,
            parent=self.results_card.body,
            action_variant="secondary",
        )
        self.results_stack = QStackedWidget(self.results_card.body)
        self.results_stack.addWidget(results_page)
        self.results_stack.addWidget(self.results_empty)
        self.results_stack.setCurrentWidget(self.results_empty)
        self.results_card.add_widget(self.results_stack, 1)
        right_layout.addWidget(self.results_card, 1)

        # Log ---------------------------------------------------------------
        self.log_card = Card("Log", right)
        self.copy_log_btn = make_button("Copy", "ghost", tooltip="Copy the log to the clipboard")
        self.save_log_btn = make_button("Save", "ghost", tooltip="Save the log to a text file")
        self.clear_btn = make_button("Clear", "ghost", tooltip="Clear the log")
        self.log_toggle_btn = make_button(
            "▾", "ghost", tooltip="Collapse log", accessible_name="Collapse log"
        )
        self.log_toggle_btn.setCheckable(True)
        self.log_toggle_btn.setChecked(True)
        self.log_toggle_btn.setFixedWidth(32)
        for button in (self.copy_log_btn, self.save_log_btn, self.clear_btn, self.log_toggle_btn):
            self.log_card.add_action(button)
        self.log_card.set_body_margins(12, 10, 12, 12)
        self.log_view = QTextEdit(self.log_card.body)
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Run output will appear here…")
        self.log_view.setFixedHeight(160)
        self.log_view.setAccessibleName("Campaign log")
        self.log_card.add_widget(self.log_view)
        right_layout.addWidget(self.log_card, 0)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([450, 650])
        page_layout.addWidget(splitter, 1)

    def _labeled(self, text: str, widget: QWidget) -> QWidget:
        container = QWidget(self.sending_card.body)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(_labeled_caption(text, container))
        layout.addWidget(widget)
        return container

    def _connect(self) -> None:
        # Source links
        self.change_resume_btn.clicked.connect(lambda: self.navigateRequested.emit("profile"))
        self.change_jobs_btn.clicked.connect(lambda: self.navigateRequested.emit("jobs"))

        # Settings-bound controls
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        self.score_spin.valueChanged.connect(self._on_score_changed)
        self.delivery_combo.currentIndexChanged.connect(self._on_delivery_changed)
        self.delay_spin.valueChanged.connect(self._on_delay_changed)
        self.cap_spin.valueChanged.connect(self._on_cap_changed)
        self.workers_spin.valueChanged.connect(self._on_workers_changed)
        self.tone_combo.currentIndexChanged.connect(self._on_tone_changed)
        self.length_combo.currentIndexChanged.connect(self._on_length_changed)

        self.mode_segmented.changed.connect(self._on_mode_changed)
        self.start_btn.clicked.connect(self.start_run)
        self.stop_btn.clicked.connect(self.stop_run)
        self.schedule_btn.clicked.connect(self._schedule_clicked)
        self.clear_btn.clicked.connect(self.log_view.clear)
        self.copy_log_btn.clicked.connect(self._copy_log)
        self.save_log_btn.clicked.connect(self._save_log)
        self.log_toggle_btn.toggled.connect(self._on_log_toggled)
        self._timer.timeout.connect(self._tick)
        self.state.settingChanged.connect(self._on_setting_changed)
        self.state.dataChanged.connect(self._refresh_source)

    # -- state sync -------------------------------------------------------
    def _on_setting_changed(self, name: str) -> None:
        if name in {
            "resume_path",
            "csv_path",
            "db_path",
            "model",
            "min_score",
            "delivery",
            "send_delay",
            "daily_send_cap",
            "evaluate_workers",
            "cover_tone",
            "cover_length",
        }:
            self._sync_from_settings()
            self._refresh_source()

    def _sync_from_settings(self) -> None:
        settings = self.context.settings
        self._syncing = True
        try:
            if self.model_combo.currentText() != settings.model:
                self.model_combo.setCurrentText(settings.model)
            self.score_spin.setValue(int(settings.min_score))
            index = self.delivery_combo.findData(settings.delivery)
            if index >= 0 and self.delivery_combo.currentIndex() != index:
                self.delivery_combo.setCurrentIndex(index)
            self.delay_spin.setValue(int(settings.send_delay))
            self.cap_spin.setValue(int(settings.daily_send_cap))
            self.workers_spin.setValue(int(settings.evaluate_workers))
            tone_index = self.tone_combo.findData(settings.cover_tone)
            if tone_index >= 0 and self.tone_combo.currentIndex() != tone_index:
                self.tone_combo.setCurrentIndex(tone_index)
            length_index = self.length_combo.findData(settings.cover_length)
            if length_index >= 0 and self.length_combo.currentIndex() != length_index:
                self.length_combo.setCurrentIndex(length_index)
        finally:
            self._syncing = False

    def refresh(self) -> None:
        self._refresh_source()

    def _refresh_source(self) -> None:
        settings = self.context.settings
        resume = settings.resume_path.strip()
        csv_path = settings.csv_path.strip()
        self.resume_path_field.set_path(resume)
        self.jobs_path_field.set_path(csv_path)

        resume_name = Path(resume).name if resume else ""
        resume_missing = bool(resume) and not Path(resume).exists()
        job_count: int | None = None
        csv_missing = False
        if csv_path and Path(csv_path).exists():
            try:
                job_count = len(load_jobs(csv_path))
            except Exception:
                job_count = None
        elif csv_path:
            csv_missing = True

        if resume_name and resume_missing:
            resume_summary = f"{resume_name} (missing)"
        else:
            resume_summary = resume_name or "No resume"

        if csv_missing:
            jobs_summary = "jobs CSV missing"
        elif job_count is None:
            jobs_summary = "jobs unreadable" if csv_path else "no jobs CSV"
        else:
            jobs_summary = f"{job_count} {'job' if job_count == 1 else 'jobs'}"

        self.source_summary_label.setText(f"{resume_summary} · {jobs_summary}")
        self.min_score_hint.setText(
            f"From Settings · jobs scoring below {int(settings.min_score)} are skipped."
        )

    def _on_model_changed(self, text: str) -> None:
        if self._syncing:
            return
        self.state.update_setting("model", text.strip())

    def _on_score_changed(self, value: int) -> None:
        if self._syncing:
            return
        self.state.update_setting("min_score", int(value))

    def _on_delivery_changed(self, *_args) -> None:
        if self._syncing:
            return
        data = self.delivery_combo.currentData()
        if data:
            self.state.update_setting("delivery", str(data))

    def _on_delay_changed(self, value: int) -> None:
        if self._syncing:
            return
        self.state.update_setting("send_delay", int(value))

    def _on_cap_changed(self, value: int) -> None:
        if self._syncing:
            return
        self.state.update_setting("daily_send_cap", int(value))

    def _on_workers_changed(self, value: int) -> None:
        if self._syncing:
            return
        self.state.update_setting("evaluate_workers", int(value))

    def _on_tone_changed(self, *_args) -> None:
        if self._syncing:
            return
        data = self.tone_combo.currentData()
        if data:
            self.state.update_setting("cover_tone", str(data))

    def _on_length_changed(self, *_args) -> None:
        if self._syncing:
            return
        data = self.length_combo.currentData()
        if data:
            self.state.update_setting("cover_length", str(data))

    def _on_mode_changed(self, data: object) -> None:
        self._send_mode = bool(data)
        if self._send_mode:
            self.review_check.setChecked(True)

    def _send_checked(self) -> bool:
        return bool(self.mode_segmented.current_data())

    def _effective_delivery(self) -> str:
        choice = self.delivery_combo.currentData() or "auto"
        if choice == "auto":
            return "gmail_api" if paths.gmail_token_path().exists() else "smtp"
        return str(choice)

    def apply_options(self, options: RunOptions) -> None:
        """Apply a saved or scheduled configuration to the setup controls."""
        self._syncing = True
        try:
            self.state.update_setting("resume_path", options.resume_path)
            self.state.update_setting("csv_path", options.csv_path)
            self.state.update_setting("model", options.model or "")
            self.state.update_setting("min_score", int(options.min_score))
            self.state.update_setting("delivery", options.delivery)
            self.state.update_setting("send_delay", int(options.send_delay))
            self.state.update_setting("daily_send_cap", int(options.max_sends_per_day))
            self.state.update_setting("evaluate_workers", int(options.evaluate_workers))
            self.state.update_setting("cover_tone", options.cover_tone)
            self.state.update_setting("cover_length", options.cover_length)
        finally:
            self._syncing = False
        self._sync_from_settings()
        self._refresh_source()
        self.mode_segmented.set_current_data(bool(options.send), emit=False)
        self._send_mode = bool(options.send)
        self.review_check.setChecked(bool(options.interactive))

    def apply_run_config(self, run: dict) -> None:
        """Load a previous run's inputs into the setup (used by Activity)."""
        self._syncing = True
        try:
            if run.get("resume_path"):
                self.state.update_setting("resume_path", str(run["resume_path"]))
            if run.get("csv_path"):
                self.state.update_setting("csv_path", str(run["csv_path"]))
            if run.get("model"):
                self.state.update_setting("model", str(run["model"]))
            if run.get("min_score") is not None:
                self.state.update_setting("min_score", int(run["min_score"]))
        finally:
            self._syncing = False
        self._sync_from_settings()
        self._refresh_source()
        self.status_label.setText(f"Loaded settings from run #{run.get('id')}.")

    # -- logging ----------------------------------------------------------
    def _append_log(self, message: str, level: str = "info") -> None:
        color = ui_theme.log_color(level, self.context.settings.theme)
        safe = html.escape(message).replace("\n", "<br>")
        scrollbar = self.log_view.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 4

        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertHtml(f'<span style="color:{color}">{safe}</span>')
        cursor.insertBlock()
        self.log_view.setTextCursor(cursor)

        document = self.log_view.document()
        excess = document.blockCount() - MAX_LOG_BLOCKS
        if excess > 0:
            trim = QTextCursor(document)
            trim.movePosition(QTextCursor.MoveOperation.Start)
            trim.movePosition(
                QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor, excess
            )
            trim.removeSelectedText()

        if at_bottom:
            self.log_view.ensureCursorVisible()

    def _copy_log(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.log_view.toPlainText())

    def _save_log(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save log", "run-log.txt", "Text files (*.txt);;All files (*)"
        )
        if not path:
            return
        try:
            Path(path).write_text(self.log_view.toPlainText(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Save log", f"Could not write {path}:\n{exc}")

    def _on_log_toggled(self, expanded: bool) -> None:
        self.log_card.body.setVisible(bool(expanded))
        self.log_toggle_btn.setText("▾" if expanded else "▸")
        self.log_toggle_btn.setToolTip("Collapse log" if expanded else "Expand log")
        self.log_toggle_btn.setAccessibleName("Collapse log" if expanded else "Expand log")

    # -- timing -----------------------------------------------------------
    def _tick(self) -> None:
        seconds = max(0, self._elapsed.elapsed() // 1000) if self._elapsed.isValid() else 0
        self.elapsed_label.setText(f"Elapsed {_format_duration(seconds)}")
        total = self._last_total
        index = self._last_index
        if total > 0 and index > 0 and index < total:
            remaining = int(round(seconds * (total - index) / index))
            self.eta_label.setText(f"ETA {_format_duration(remaining)}")
        elif total > 0 and index >= total:
            self.eta_label.setText("ETA 00:00")
        else:
            self.eta_label.setText("ETA —")

    def _finish_timing(self) -> None:
        self._timer.stop()
        self._tick()

    # -- running state ----------------------------------------------------
    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.schedule_btn.setEnabled(not running)
        for widget in (
            self.mode_segmented,
            self.model_combo,
            self.score_spin,
            self.delivery_combo,
            self.delay_spin,
            self.cap_spin,
            self.workers_spin,
            self.review_check,
            self.tone_combo,
            self.length_combo,
        ):
            widget.setEnabled(not running)

    def _reset_counters(self) -> None:
        self._counts = {"evaluated": 0, "sent": 0, "dry_run": 0, "skipped": 0}
        for tile in (self.evaluated_stat, self.sent_stat, self.dry_stat, self.skipped_stat):
            tile.set_value(0)

    def _apply_counts(self, evaluated: int, sent: int, dry_run: int, skipped: int) -> None:
        self.evaluated_stat.set_value(evaluated)
        self.sent_stat.set_value(sent)
        self.dry_stat.set_value(dry_run)
        self.skipped_stat.set_value(skipped)

    # -- results empty state ----------------------------------------------
    def _show_results_empty(self, title: str, message: str, action_text: str = "") -> None:
        self.results_empty.set_icon("▷")
        self.results_empty.set_title(title)
        self.results_empty.set_message(message)
        self.results_empty.set_action(action_text, self.start_run if action_text else None)
        self.results_stack.setCurrentWidget(self.results_empty)

    # -- actions ----------------------------------------------------------
    def _collect_options(self) -> RunOptions | None:
        settings = self.context.settings
        resume = settings.resume_path.strip()
        csv_path = settings.csv_path.strip()
        if not resume or not Path(resume).exists():
            QMessageBox.warning(self, "Run", f"Resume PDF not found:\n{resume or '(empty)'}")
            return None
        if not csv_path or not Path(csv_path).exists():
            QMessageBox.warning(self, "Run", f"Jobs CSV not found:\n{csv_path or '(empty)'}")
            return None
        if not (os.environ.get("GEMINI_API_KEY") or "").strip():
            QMessageBox.warning(
                self,
                "Run",
                "GEMINI_API_KEY is missing. Add it in Settings → Accounts before running.",
            )
            return None

        send = self._send_checked()
        delivery = self._effective_delivery()
        token_path = paths.gmail_token_path()
        if send and delivery == "gmail_api":
            if not token_path.exists():
                QMessageBox.warning(
                    self,
                    "Run",
                    "Gmail API is not connected. Open Settings → Accounts and click Connect Gmail.",
                )
                return None
            if not (os.environ.get("GMAIL_ADDRESS") or "").strip():
                QMessageBox.warning(
                    self,
                    "Run",
                    "Set the Gmail address in Settings → Accounts (it is used as the From header).",
                )
                return None
        elif send and not (
            (os.environ.get("GMAIL_ADDRESS") or "").strip()
            and (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        ):
            QMessageBox.warning(
                self,
                "Run",
                "SMTP sending requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD. "
                "Set them in Settings → Accounts, or connect the Gmail API instead.",
            )
            return None

        model = (self.model_combo.currentText() or "").strip() or RECOMMENDED_MODEL
        score = int(self.score_spin.value())
        self.state.update_setting("model", model)
        self.state.update_setting("min_score", score)

        return RunOptions(
            resume_path=resume,
            csv_path=csv_path,
            db_path=settings.db_path,
            min_score=score,
            send=send,
            interactive=self.review_check.isChecked(),
            force_ocr=False,
            model=model,
            delivery=delivery,
            gmail_token_path=str(token_path),
            send_delay=float(self.delay_spin.value()),
            max_sends_per_day=int(self.cap_spin.value()),
            evaluate_workers=int(self.workers_spin.value()),
            cover_tone=self.tone_combo.currentData(),
            cover_length=self.length_combo.currentData(),
        )

    def start_run(self) -> None:
        options = self._collect_options()
        if options is not None:
            self._launch(options)

    def is_running(self) -> bool:
        return self._worker is not None

    def start_from_options(self, options: RunOptions) -> None:
        """Apply a saved/scheduled configuration and start it."""
        self.apply_options(options)
        self.start_run()

    def _schedule_clicked(self) -> None:
        options = self._collect_options()
        if options is not None:
            self.scheduleRequested.emit(options)

    def _launch(self, options: RunOptions) -> None:
        self._send_mode = options.send
        self._run_id = database.start_run(
            self.context.history,
            mode="send" if options.send else "dry_run",
            min_score=options.min_score,
            model=options.model or "",
            resume_path=options.resume_path,
            csv_path=options.csv_path,
        )

        worker = BatchWorker(options)
        worker.signals.log.connect(self._append_log)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.evaluated.connect(self._on_evaluated)
        worker.signals.draft.connect(self._on_draft)
        worker.signals.outcome.connect(self._on_outcome)
        worker.signals.result.connect(self._on_result)
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(self._on_finished)
        self._worker = worker

        self._reset_counters()
        self.outcome_table.setRowCount(0)
        self._show_results_empty(
            "Evaluating jobs…", "Results will appear here as each job finishes."
        )
        self.current_label.clear()
        self.progress.setRange(0, 0)  # busy until the first progress event
        self.progress_label.setText("")
        self._last_total = 0
        self._last_index = 0
        self.elapsed_label.setText("Elapsed 00:00")
        self.eta_label.setText("ETA —")
        self.status_label.setText("Running…")
        self._append_log(
            f"Starting {'send' if options.send else 'dry-run'} batch "
            f"(min score {options.min_score}, review={options.interactive}).",
            "info",
        )
        self._elapsed.start()
        self._timer.start()
        self._set_running(True)
        self.state.set_run_started()
        QThreadPool.globalInstance().start(worker)

    def stop_run(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.stop_btn.setEnabled(False)
            self.status_label.setText("Stopping after the current job…")

    # -- worker slots -----------------------------------------------------
    def _on_progress(self, index: int, total: int) -> None:
        self._last_index = max(0, int(index))
        self._last_total = max(0, int(total))
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(index)
        self.progress_label.setText(f"{index}/{total}")
        self.state.set_run_progress(index, total)
        self._tick()

    def _on_evaluated(self, job: dict[str, str], result: dict) -> None:
        self._counts["evaluated"] += 1
        self.evaluated_stat.set_value(self._counts["evaluated"])
        self.current_label.setText(
            f"Evaluating: {job.get('company', '')} / {job.get('role', '')} "
            f"(score {result.get('fit_score', '?')})"
        )

    def _on_draft(self, job: dict[str, str], result: dict) -> None:
        if self._worker is None:
            return
        dialog = DraftDialog(job, result, self._send_mode, self)
        dialog.exec()
        edited = dialog.draft if dialog.decision == "send" else None
        self._worker.resolve_draft(dialog.decision, edited)

    def _on_outcome(self, outcome: JobOutcome) -> None:
        if outcome.status in self._counts:
            self._counts[outcome.status] += 1
        elif outcome.status == "error":
            self._counts["skipped"] += 1
        self._apply_counts(**self._counts)
        self._add_outcome_row(outcome)
        self.results_stack.setCurrentIndex(0)

        if self._run_id is None:
            return
        job = outcome.job
        result = outcome.result or {}
        database.record_run_item(
            self.context.history,
            self._run_id,
            company=job.get("company", ""),
            role=job.get("role", ""),
            recipient_email=job.get("hr_email", ""),
            fit_score=outcome.score,
            status=outcome.status,
            subject=str(result.get("subject", "")),
            body=str(result.get("body", "")),
            error=outcome.error,
        )

    def _add_outcome_row(self, outcome: JobOutcome) -> None:
        job = outcome.job
        row = self.outcome_table.rowCount()
        self.outcome_table.insertRow(row)
        values = [
            job.get("company", ""),
            job.get("role", ""),
            "" if outcome.score is None else str(outcome.score),
            outcome.status,
        ]
        for column, value in enumerate(values[:3]):
            item = QTableWidgetItem(value)
            if outcome.error:
                item.setToolTip(outcome.error)
            if column == 2:
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            self.outcome_table.setItem(row, column, item)

        chip = StatusChip(status=outcome.status, parent=self.outcome_table)
        if outcome.error:
            chip.setToolTip(outcome.error)
        chip_holder = QWidget(self.outcome_table)
        chip_layout = QHBoxLayout(chip_holder)
        chip_layout.setContentsMargins(8, 0, 8, 0)
        chip_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        chip_layout.addWidget(chip)
        self.outcome_table.setCellWidget(row, 3, chip_holder)
        self.outcome_table.scrollToBottom()

    def _on_result(self, summary: RunSummary) -> None:
        self._finish_timing()
        if self._run_id is not None:
            database.finish_run(
                self.context.history,
                self._run_id,
                status="cancelled" if summary.cancelled else "completed",
                evaluated=summary.evaluated,
                sent=summary.sent,
                dry_run=summary.dry_run,
                skipped=summary.skipped,
            )
            self._run_id = None
        self._apply_counts(
            summary.evaluated, summary.sent, summary.dry_run, summary.skipped
        )
        self.status_label.setText(
            f"Finished: {summary.evaluated} evaluated, {summary.sent} sent, "
            f"{summary.dry_run} dry-run, {summary.skipped} skipped"
            + (" (stopped)" if summary.cancelled else "")
        )
        self.current_label.clear()
        self._append_log(self.status_label.text(), "success")
        if self.outcome_table.rowCount() == 0:
            self._show_results_empty(
                "No results",
                "No jobs were evaluated. Check the jobs CSV and try again.",
                "Start campaign",
            )
        self.context.runFinished.emit()
        window = self.window()
        if window is not None and not window.isActiveWindow():
            QApplication.alert(window, 0)

    def _on_error(self, message: str) -> None:
        self._finish_timing()
        if self._run_id is not None:
            database.finish_run(
                self.context.history, self._run_id, status="failed", error=message
            )
            self._run_id = None
        self._append_log(f"Run failed: {message}", "error")
        self.status_label.setText("Run failed.")
        self.current_label.clear()
        if self.outcome_table.rowCount() == 0:
            self._show_results_empty(
                "Run failed", "Fix the problem above, then start the campaign again."
            )
        self.state.set_run_finished()
        self.state.notify_data_changed()
        QMessageBox.critical(self, "Run failed", message)

    def _on_finished(self) -> None:
        self._worker = None
        self._set_running(False)
        if self._run_id is None and self.progress.maximum() > 0:
            self.progress.setRange(0, max(1, self._last_total or 1))
            self.progress.setValue(self.progress.maximum() if self._last_total else 0)
        self.state.set_run_finished()


__all__ = ["CampaignPage", "MAX_LOG_BLOCKS", "MODEL_CHOICES"]
