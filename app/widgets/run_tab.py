"""Run tab: configure and execute a batch in the background."""

from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QThreadPool
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import database, theme
from app.context import AppContext
from app.widgets.draft_dialog import DraftDialog
from app.workers import BatchWorker
from src.batch import JobOutcome, RunOptions, RunSummary

LEVEL_COLORS = {
    "error": theme.DANGER,
    "warning": theme.WARNING,
    "success": theme.SUCCESS,
}


class RunTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._worker: BatchWorker | None = None
        self._run_id: int | None = None
        self._send_mode = False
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
        self.model_edit.setPlaceholderText("gemini-2.5-flash")
        options_row.addWidget(self.model_edit, 1)
        options_row.addWidget(QLabel("Min score:"))
        self.score_spin = QSpinBox()
        self.score_spin.setRange(1, 100)
        options_row.addWidget(self.score_spin)
        config_layout.addLayout(options_row)

        checks = QHBoxLayout()
        self.send_check = QCheckBox("Send emails (otherwise dry-run)")
        self.review_check = QCheckBox("Review each draft")
        self.force_ocr_check = QCheckBox("Force OCR")
        checks.addWidget(self.send_check)
        checks.addWidget(self.review_check)
        checks.addWidget(self.force_ocr_check)
        checks.addStretch(1)
        config_layout.addLayout(checks)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("Start run")
        self.start_btn.setProperty("accent", True)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setProperty("danger", True)
        self.stop_btn.setEnabled(False)
        actions.addWidget(self.start_btn)
        actions.addWidget(self.stop_btn)
        actions.addStretch(1)
        self.status_label = QLabel("Ready.")
        self.status_label.setProperty("muted", True)
        actions.addWidget(self.status_label)
        config_layout.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        config_layout.addWidget(self.progress)
        layout.addWidget(config)

        log_group = QGroupBox("Log")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Run output will appear here…")
        log_layout.addWidget(self.log_view)
        log_actions = QHBoxLayout()
        log_actions.addStretch(1)
        self.clear_btn = QPushButton("Clear log")
        log_actions.addWidget(self.clear_btn)
        log_layout.addLayout(log_actions)
        layout.addWidget(log_group, 1)

        hint = QLabel(
            "Credentials are read from .env: GEMINI_API_KEY, and GMAIL_ADDRESS / "
            "GMAIL_APP_PASSWORD when sending."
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
        self.send_check.toggled.connect(self._on_send_toggled)
        self.start_btn.clicked.connect(self._start)
        self.stop_btn.clicked.connect(self._stop)
        self.clear_btn.clicked.connect(self.log_view.clear)
        self.context.settingChanged.connect(self._on_setting_changed)

    # -- state ------------------------------------------------------------
    def _refresh_from_settings(self) -> None:
        settings = self.context.settings
        self.resume_edit.setText(settings.resume_path)
        self.csv_edit.setText(settings.csv_path)
        self.model_edit.setText(settings.model)
        self.score_spin.setValue(settings.min_score)

    def _on_setting_changed(self, name: str) -> None:
        if name == "resume_path":
            self.resume_edit.setText(self.context.settings.resume_path)
        elif name == "csv_path":
            self.csv_edit.setText(self.context.settings.csv_path)
        elif name == "model":
            self.model_edit.setText(self.context.settings.model)
        elif name == "min_score":
            self.score_spin.setValue(self.context.settings.min_score)

    def _on_send_toggled(self, checked: bool) -> None:
        if checked:
            self.review_check.setChecked(True)

    def _browse(self, target: QLineEdit, file_filter: str) -> None:
        start = target.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select file", start, file_filter)
        if path:
            target.setText(path)
            target.editingFinished.emit()

    # -- logging ----------------------------------------------------------
    def _append_log(self, message: str, level: str = "info") -> None:
        color = LEVEL_COLORS.get(level, theme.TEXT)
        safe = html.escape(message).replace("\n", "<br>")
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.log_view.setTextCursor(cursor)
        self.log_view.insertHtml(f'<span style="color:{color}">{safe}</span><br>')
        self.log_view.ensureCursorVisible()

    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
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
        ):
            widget.setEnabled(not running)

    # -- actions ----------------------------------------------------------
    def _start(self) -> None:
        resume = self.resume_edit.text().strip()
        csv_path = self.csv_edit.text().strip()
        if not resume or not Path(resume).exists():
            QMessageBox.warning(self, "Run", f"Resume PDF not found:\n{resume or '(empty)'}")
            return
        if not csv_path or not Path(csv_path).exists():
            QMessageBox.warning(self, "Run", f"Jobs CSV not found:\n{csv_path or '(empty)'}")
            return
        if not (os.environ.get("GEMINI_API_KEY") or "").strip():
            QMessageBox.warning(
                self,
                "Run",
                "GEMINI_API_KEY is missing. Add it to .env or the environment before running.",
            )
            return

        send = self.send_check.isChecked()
        if send and not (
            (os.environ.get("GMAIL_ADDRESS") or "").strip()
            and (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        ):
            QMessageBox.warning(
                self,
                "Run",
                "Sending requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env.",
            )
            return

        self._send_mode = send
        model = self.model_edit.text().strip()
        score = int(self.score_spin.value())
        self.context.update_setting("resume_path", resume)
        self.context.update_setting("csv_path", csv_path)
        self.context.update_setting("model", model)
        self.context.update_setting("min_score", score)

        options = RunOptions(
            resume_path=resume,
            csv_path=csv_path,
            db_path=self.context.settings.db_path,
            min_score=score,
            send=send,
            interactive=self.review_check.isChecked(),
            force_ocr=self.force_ocr_check.isChecked(),
            model=model or None,
        )
        self._run_id = database.start_run(
            self.context.history,
            mode="send" if send else "dry_run",
            min_score=score,
            model=model,
            resume_path=resume,
            csv_path=csv_path,
        )

        worker = BatchWorker(options)
        worker.signals.log.connect(self._append_log)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.draft.connect(self._on_draft)
        worker.signals.outcome.connect(self._on_outcome)
        worker.signals.result.connect(self._on_result)
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(self._on_finished)
        self._worker = worker

        self.progress.setRange(0, 0)  # busy until the first progress event
        self.status_label.setText("Running…")
        self._append_log(
            f"Starting {'send' if send else 'dry-run'} batch "
            f"(min score {score}, review={options.interactive}).",
            "info",
        )
        self._set_running(True)
        QThreadPool.globalInstance().start(worker)

    def _stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.stop_btn.setEnabled(False)
            self.status_label.setText("Stopping after the current job…")

    # -- worker slots -----------------------------------------------------
    def _on_progress(self, index: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(index)

    def _on_draft(self, job: dict[str, str], result: dict) -> None:
        if self._worker is None:
            return
        dialog = DraftDialog(job, result, self._send_mode, self)
        dialog.exec()
        edited = dialog.result if dialog.decision == "send" else None
        self._worker.resolve_draft(dialog.decision, edited)

    def _on_outcome(self, outcome: JobOutcome) -> None:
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

    def _on_result(self, summary: RunSummary) -> None:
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
        self.status_label.setText(
            f"Finished: {summary.evaluated} evaluated, {summary.sent} sent, "
            f"{summary.dry_run} dry-run, {summary.skipped} skipped"
            + (" (stopped)" if summary.cancelled else "")
        )
        self._append_log(self.status_label.text(), "success")
        self.context.runFinished.emit()

    def _on_error(self, message: str) -> None:
        if self._run_id is not None:
            database.finish_run(
                self.context.history, self._run_id, status="failed", error=message
            )
            self._run_id = None
        self._append_log(f"Run failed: {message}", "error")
        self.status_label.setText("Run failed.")
        QMessageBox.critical(self, "Run failed", message)

    def _on_finished(self) -> None:
        self._worker = None
        self._set_running(False)
        if self._run_id is None and self.progress.maximum() > 0:
            self.progress.setValue(self.progress.maximum())
