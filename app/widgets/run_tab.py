"""Run tab: configure and execute a batch in the background."""

from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import database, paths, theme
from app.context import AppContext
from app.widgets.draft_dialog import DraftDialog
from app.workers import BatchWorker
from src.batch import JobOutcome, RunOptions, RunSummary
from src.llm_matcher import LENGTH_CHOICES, RECOMMENDED_MODEL, TONE_CHOICES

MAX_LOG_BLOCKS = 2000


class StatCard(QFrame):
    """Small counter card used for the live run summary."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("stat", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(0)
        self.value_label = QLabel("0")
        self.value_label.setProperty("statValue", True)
        caption = QLabel(title)
        caption.setProperty("muted", True)
        layout.addWidget(self.value_label)
        layout.addWidget(caption)

    def set_value(self, value: int) -> None:
        self.value_label.setText(str(value))


class RunTab(QWidget):
    scheduleRequested = Signal(object)

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._worker: BatchWorker | None = None
        self._run_id: int | None = None
        self._send_mode = False
        self._counts = {"evaluated": 0, "sent": 0, "dry_run": 0, "skipped": 0}
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._build_ui()
        self._connect()
        self._refresh_from_settings()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        config = QGroupBox("Batch run")
        config_layout = QVBoxLayout(config)

        resume_row = QHBoxLayout()
        resume_row.addWidget(QLabel("Resume:"))
        self.resume_edit = QLineEdit()
        self.resume_browse = QPushButton("Browse…")
        resume_row.addWidget(self.resume_edit, 1)
        resume_row.addWidget(self.resume_browse)
        config_layout.addLayout(resume_row)

        csv_row = QHBoxLayout()
        csv_row.addWidget(QLabel("Jobs CSV:"))
        self.csv_edit = QLineEdit()
        self.csv_browse = QPushButton("Browse…")
        csv_row.addWidget(self.csv_edit, 1)
        csv_row.addWidget(self.csv_browse)
        config_layout.addLayout(csv_row)

        options_row = QHBoxLayout()
        options_row.addWidget(QLabel("Model:"))
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText(RECOMMENDED_MODEL)
        options_row.addWidget(self.model_edit, 1)
        options_row.addWidget(QLabel("Min score:"))
        self.score_spin = QSpinBox()
        self.score_spin.setRange(1, 100)
        options_row.addWidget(self.score_spin)
        options_row.addWidget(QLabel("Delivery:"))
        self.delivery_combo = QComboBox()
        self.delivery_combo.addItem("Auto (Gmail API if connected)", "auto")
        self.delivery_combo.addItem("Gmail API (OAuth)", "gmail_api")
        self.delivery_combo.addItem("SMTP (App Password)", "smtp")
        self.delivery_combo.setToolTip(
            "Gmail API uses OAuth2 (no App Password). SMTP uses GMAIL_ADDRESS + GMAIL_APP_PASSWORD."
        )
        options_row.addWidget(self.delivery_combo)
        config_layout.addLayout(options_row)

        checks = QHBoxLayout()
        self.send_check = QCheckBox("Send emails (otherwise dry-run)")
        self.send_check.setToolTip("Actually send emails. Leave unchecked for a safe dry-run.")
        self.review_check = QCheckBox("Review each draft")
        self.review_check.setToolTip("Open each qualifying draft for approval before it is sent.")
        self.force_ocr_check = QCheckBox("Force OCR")
        self.force_ocr_check.setToolTip("Ignore the cached resume text and run OCR again.")
        checks.addWidget(self.send_check)
        checks.addWidget(self.review_check)
        checks.addWidget(self.force_ocr_check)
        checks.addStretch(1)
        config_layout.addLayout(checks)

        throttle_row = QHBoxLayout()
        throttle_row.addWidget(QLabel("Delay between emails:"))
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 600)
        self.delay_spin.setSuffix(" s")
        self.delay_spin.setToolTip("Pause between sends to avoid Gmail rate limits.")
        throttle_row.addWidget(self.delay_spin)
        throttle_row.addWidget(QLabel("Daily send cap:"))
        self.cap_spin = QSpinBox()
        self.cap_spin.setRange(0, 1000)
        self.cap_spin.setSpecialValueText("Unlimited")
        self.cap_spin.setToolTip("Stop sending after this many emails today (0 = unlimited).")
        throttle_row.addWidget(self.cap_spin)
        throttle_row.addWidget(QLabel("Eval workers:"))
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 5)
        self.workers_spin.setToolTip(
            "Concurrent Gemini evaluations. Higher is faster but uses more rate limit."
        )
        throttle_row.addWidget(self.workers_spin)
        throttle_row.addStretch(1)
        config_layout.addLayout(throttle_row)

        style_row = QHBoxLayout()
        style_row.addWidget(QLabel("Cover tone:"))
        self.tone_combo = QComboBox()
        for key in TONE_CHOICES:
            self.tone_combo.addItem(key.title(), key)
        style_row.addWidget(self.tone_combo)
        style_row.addWidget(QLabel("Length:"))
        self.length_combo = QComboBox()
        for key, words in LENGTH_CHOICES.items():
            self.length_combo.addItem(f"{key.title()} (≤{words} words)", key)
        style_row.addWidget(self.length_combo)
        style_row.addStretch(1)
        config_layout.addLayout(style_row)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("Start run")
        self.start_btn.setProperty("accent", True)
        self.start_btn.setToolTip("Run the batch in the background (Ctrl+R)")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setProperty("danger", True)
        self.stop_btn.setToolTip("Stop after the current job (Ctrl+.)")
        self.stop_btn.setEnabled(False)
        self.schedule_btn = QPushButton("Schedule…")
        self.schedule_btn.setToolTip("Queue this run for a later time")
        actions.addWidget(self.start_btn)
        actions.addWidget(self.stop_btn)
        actions.addWidget(self.schedule_btn)
        actions.addStretch(1)
        self.elapsed_label = QLabel("00:00")
        self.elapsed_label.setProperty("muted", True)
        actions.addWidget(self.elapsed_label)
        self.status_label = QLabel("Ready.")
        self.status_label.setProperty("muted", True)
        actions.addWidget(self.status_label)
        config_layout.addLayout(actions)

        stats = QHBoxLayout()
        self.evaluated_stat = StatCard("Evaluated")
        self.sent_stat = StatCard("Sent")
        self.dry_stat = StatCard("Dry-run")
        self.skipped_stat = StatCard("Skipped")
        for card in (self.evaluated_stat, self.sent_stat, self.dry_stat, self.skipped_stat):
            stats.addWidget(card)
        config_layout.addLayout(stats)

        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress_label = QLabel("")
        self.progress_label.setProperty("muted", True)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)
        config_layout.addLayout(progress_row)

        self.current_label = QLabel("")
        self.current_label.setProperty("muted", True)
        config_layout.addWidget(self.current_label)
        layout.addWidget(config)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Orientation.Vertical)

        outcomes_group = QGroupBox("Job results")
        outcomes_layout = QVBoxLayout(outcomes_group)
        self.outcome_table = QTableWidget(0, 4)
        self.outcome_table.setHorizontalHeaderLabels(["Company", "Role", "Score", "Status"])
        self.outcome_table.verticalHeader().setVisible(False)
        self.outcome_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.outcome_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.outcome_table.setAlternatingRowColors(True)
        header = self.outcome_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        outcomes_layout.addWidget(self.outcome_table)
        splitter.addWidget(outcomes_group)

        log_group = QGroupBox("Log")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Run output will appear here…")
        log_layout.addWidget(self.log_view)
        log_actions = QHBoxLayout()
        log_actions.addStretch(1)
        self.copy_log_btn = QPushButton("Copy log")
        self.save_log_btn = QPushButton("Save log…")
        self.clear_btn = QPushButton("Clear log")
        log_actions.addWidget(self.copy_log_btn)
        log_actions.addWidget(self.save_log_btn)
        log_actions.addWidget(self.clear_btn)
        log_layout.addLayout(log_actions)
        splitter.addWidget(log_group)
        splitter.setSizes([180, 420])
        layout.addWidget(splitter, 1)

        hint = QLabel(
            "Sending uses Gmail API OAuth (connect it in Settings) or SMTP "
            "(GMAIL_ADDRESS / GMAIL_APP_PASSWORD). GEMINI_API_KEY is always required."
        )
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _connect(self) -> None:
        self.resume_browse.clicked.connect(lambda: self._browse(self.resume_edit, "PDF files (*.pdf)"))
        self.csv_browse.clicked.connect(lambda: self._browse(self.csv_edit, "CSV files (*.csv)"))
        self.resume_edit.editingFinished.connect(
            lambda: self.context.update_setting("resume_path", self.resume_edit.text().strip())
        )
        self.csv_edit.editingFinished.connect(
            lambda: self.context.update_setting("csv_path", self.csv_edit.text().strip())
        )
        self.model_edit.editingFinished.connect(
            lambda: self.context.update_setting("model", self.model_edit.text().strip())
        )
        self.score_spin.valueChanged.connect(
            lambda value: self.context.update_setting("min_score", int(value))
        )
        self.delivery_combo.currentIndexChanged.connect(
            lambda: self.context.update_setting("delivery", self.delivery_combo.currentData())
        )
        self.delay_spin.valueChanged.connect(
            lambda value: self.context.update_setting("send_delay", int(value))
        )
        self.cap_spin.valueChanged.connect(
            lambda value: self.context.update_setting("daily_send_cap", int(value))
        )
        self.workers_spin.valueChanged.connect(
            lambda value: self.context.update_setting("evaluate_workers", int(value))
        )
        self.tone_combo.currentIndexChanged.connect(
            lambda: self.context.update_setting("cover_tone", self.tone_combo.currentData())
        )
        self.length_combo.currentIndexChanged.connect(
            lambda: self.context.update_setting("cover_length", self.length_combo.currentData())
        )
        self.send_check.toggled.connect(self._on_send_toggled)
        self.start_btn.clicked.connect(self.start_run)
        self.stop_btn.clicked.connect(self.stop_run)
        self.schedule_btn.clicked.connect(self._schedule_clicked)
        self.clear_btn.clicked.connect(self.log_view.clear)
        self.copy_log_btn.clicked.connect(self._copy_log)
        self.save_log_btn.clicked.connect(self._save_log)
        self._timer.timeout.connect(self._tick)
        self.context.settingChanged.connect(self._on_setting_changed)

    # -- state ------------------------------------------------------------
    def _refresh_from_settings(self) -> None:
        settings = self.context.settings
        self.resume_edit.setText(settings.resume_path)
        self.csv_edit.setText(settings.csv_path)
        self.model_edit.setText(settings.model)
        self.score_spin.setValue(settings.min_score)
        index = self.delivery_combo.findData(settings.delivery)
        self.delivery_combo.setCurrentIndex(index if index >= 0 else 0)
        self.delay_spin.setValue(settings.send_delay)
        self.cap_spin.setValue(settings.daily_send_cap)
        self.workers_spin.setValue(settings.evaluate_workers)
        self.tone_combo.setCurrentIndex(max(0, self.tone_combo.findData(settings.cover_tone)))
        self.length_combo.setCurrentIndex(
            max(0, self.length_combo.findData(settings.cover_length))
        )

    def _on_setting_changed(self, name: str) -> None:
        if name == "resume_path":
            self.resume_edit.setText(self.context.settings.resume_path)
        elif name == "csv_path":
            self.csv_edit.setText(self.context.settings.csv_path)
        elif name == "model":
            self.model_edit.setText(self.context.settings.model)
        elif name == "min_score":
            self.score_spin.setValue(self.context.settings.min_score)
        elif name == "delivery":
            index = self.delivery_combo.findData(self.context.settings.delivery)
            if index >= 0:
                self.delivery_combo.setCurrentIndex(index)
        elif name == "send_delay":
            self.delay_spin.setValue(self.context.settings.send_delay)
        elif name == "daily_send_cap":
            self.cap_spin.setValue(self.context.settings.daily_send_cap)
        elif name == "evaluate_workers":
            self.workers_spin.setValue(self.context.settings.evaluate_workers)
        elif name == "cover_tone":
            index = self.tone_combo.findData(self.context.settings.cover_tone)
            if index >= 0:
                self.tone_combo.setCurrentIndex(index)
        elif name == "cover_length":
            index = self.length_combo.findData(self.context.settings.cover_length)
            if index >= 0:
                self.length_combo.setCurrentIndex(index)

    def _effective_delivery(self) -> str:
        choice = self.delivery_combo.currentData() or "auto"
        if choice == "auto":
            return "gmail_api" if paths.gmail_token_path().exists() else "smtp"
        return str(choice)

    def _on_send_toggled(self, checked: bool) -> None:
        if checked:
            self.review_check.setChecked(True)

    def apply_run_config(self, run: dict) -> None:
        """Load a previous run's inputs into the form (for a retry)."""
        if run.get("resume_path"):
            self.resume_edit.setText(str(run["resume_path"]))
        if run.get("csv_path"):
            self.csv_edit.setText(str(run["csv_path"]))
        if run.get("model"):
            self.model_edit.setText(str(run["model"]))
        if run.get("min_score") is not None:
            self.score_spin.setValue(int(run["min_score"]))
        self.status_label.setText(f"Loaded settings from run #{run.get('id')}.")

    def _browse(self, target: QLineEdit, file_filter: str) -> None:
        start = target.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select file", start, file_filter)
        if path:
            target.setText(path)
            target.editingFinished.emit()

    # -- logging ----------------------------------------------------------
    def _append_log(self, message: str, level: str = "info") -> None:
        color = theme.log_color(level)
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
        QApplication.clipboard().setText(self.log_view.toPlainText())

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

    # -- timer ------------------------------------------------------------
    def _tick(self) -> None:
        seconds = max(0, self._elapsed.elapsed() // 1000)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        self.elapsed_label.setText(
            f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
        )

    # -- running state ----------------------------------------------------
    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.schedule_btn.setEnabled(not running)
        for widget in (
            self.resume_edit,
            self.resume_browse,
            self.csv_edit,
            self.csv_browse,
            self.model_edit,
            self.score_spin,
            self.send_check,
            self.review_check,
            self.force_ocr_check,
            self.delay_spin,
            self.cap_spin,
            self.workers_spin,
            self.tone_combo,
            self.length_combo,
        ):
            widget.setEnabled(not running)

    def _reset_counters(self) -> None:
        self._counts = {"evaluated": 0, "sent": 0, "dry_run": 0, "skipped": 0}
        for card in (self.evaluated_stat, self.sent_stat, self.dry_stat, self.skipped_stat):
            card.set_value(0)

    def _apply_counts(self, evaluated: int, sent: int, dry_run: int, skipped: int) -> None:
        self.evaluated_stat.set_value(evaluated)
        self.sent_stat.set_value(sent)
        self.dry_stat.set_value(dry_run)
        self.skipped_stat.set_value(skipped)

    # -- actions ----------------------------------------------------------
    def _collect_options(self) -> RunOptions | None:
        resume = self.resume_edit.text().strip()
        csv_path = self.csv_edit.text().strip()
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
                "GEMINI_API_KEY is missing. Add it to .env or the environment before running.",
            )
            return None

        send = self.send_check.isChecked()
        delivery = self._effective_delivery()
        token_path = paths.gmail_token_path()
        if send and delivery == "gmail_api":
            if not token_path.exists():
                QMessageBox.warning(
                    self,
                    "Run",
                    "Gmail API is not connected. Open Settings → Gmail API and "
                    "click Connect Gmail.",
                )
                return None
            if not (os.environ.get("GMAIL_ADDRESS") or "").strip():
                QMessageBox.warning(
                    self,
                    "Run",
                    "Set the Gmail address in Settings (it is used as the From header).",
                )
                return None
        elif send and not (
            (os.environ.get("GMAIL_ADDRESS") or "").strip()
            and (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        ):
            QMessageBox.warning(
                self,
                "Run",
                "SMTP sending requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env. "
                "Alternatively connect the Gmail API in Settings.",
            )
            return None

        model = self.model_edit.text().strip()
        score = int(self.score_spin.value())
        self.context.update_setting("resume_path", resume)
        self.context.update_setting("csv_path", csv_path)
        self.context.update_setting("model", model)
        self.context.update_setting("min_score", score)

        return RunOptions(
            resume_path=resume,
            csv_path=csv_path,
            db_path=self.context.settings.db_path,
            min_score=score,
            send=send,
            interactive=self.review_check.isChecked(),
            force_ocr=self.force_ocr_check.isChecked(),
            model=model or None,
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

    def apply_options(self, options: RunOptions) -> None:
        self.resume_edit.setText(options.resume_path)
        self.csv_edit.setText(options.csv_path)
        self.model_edit.setText(options.model or "")
        self.score_spin.setValue(int(options.min_score))
        self.send_check.setChecked(bool(options.send))
        self.review_check.setChecked(bool(options.interactive))
        self.force_ocr_check.setChecked(bool(options.force_ocr))
        delivery_index = self.delivery_combo.findData(options.delivery)
        if delivery_index >= 0:
            self.delivery_combo.setCurrentIndex(delivery_index)
        self.delay_spin.setValue(int(options.send_delay))
        self.cap_spin.setValue(int(options.max_sends_per_day))
        self.workers_spin.setValue(int(options.evaluate_workers))
        tone_index = self.tone_combo.findData(options.cover_tone)
        if tone_index >= 0:
            self.tone_combo.setCurrentIndex(tone_index)
        length_index = self.length_combo.findData(options.cover_length)
        if length_index >= 0:
            self.length_combo.setCurrentIndex(length_index)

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
        self.current_label.clear()
        self.progress.setRange(0, 0)  # busy until the first progress event
        self.progress_label.setText("")
        self.status_label.setText("Running…")
        self._append_log(
            f"Starting {'send' if options.send else 'dry-run'} batch "
            f"(min score {options.min_score}, review={options.interactive}).",
            "info",
        )
        self._elapsed.start()
        self._timer.start()
        self._set_running(True)
        QThreadPool.globalInstance().start(worker)

    def stop_run(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.stop_btn.setEnabled(False)
            self.status_label.setText("Stopping after the current job…")

    # -- worker slots -----------------------------------------------------
    def _on_progress(self, index: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(index)
        self.progress_label.setText(f"{index}/{total}")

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
            "" if outcome.score is None else outcome.score,
            outcome.status,
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            if column == 3:
                item.setForeground(QColor(theme.status_color(outcome.status)))
            if outcome.error:
                item.setToolTip(outcome.error)
            self.outcome_table.setItem(row, column, item)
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
        self.context.runFinished.emit()
        if not self.window().isActiveWindow():
            QApplication.alert(self.window(), 0)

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
        QMessageBox.critical(self, "Run failed", message)

    def _finish_timing(self) -> None:
        self._timer.stop()
        self._tick()

    def _on_finished(self) -> None:
        self._worker = None
        self._set_running(False)
        if self._run_id is None and self.progress.maximum() > 0:
            self.progress.setValue(self.progress.maximum())
