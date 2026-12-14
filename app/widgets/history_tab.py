"""History tab: browse logged applications and past batch runs."""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import backups, database, theme
from app.context import AppContext
from app.replies import scan_replies
from app.workers import TaskWorker
from src.db import (
    PIPELINE_STAGES,
    add_suppressed,
    application_status_counts,
    clear_applications,
    count_applications,
    count_follow_ups_due,
    delete_application,
    list_applications,
    update_application_status,
    update_application_tracking,
)

PAGE_SIZE = 100

APPLICATION_EXPORT_FIELDS = [
    "id",
    "applied_at",
    "company",
    "role",
    "recipient_email",
    "fit_score",
    "status",
    "stage",
    "notes",
    "follow_up_at",
    "subject",
    "body",
]

RUN_ITEM_EXPORT_FIELDS = [
    "id",
    "created_at",
    "company",
    "role",
    "recipient_email",
    "fit_score",
    "status",
    "subject",
    "body",
    "error",
]


def format_timestamp(value: str | None) -> str:
    """Render an ISO timestamp as local ``YYYY-MM-DD HH:MM``."""
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def make_table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(26)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def set_column_modes(
    table: QTableWidget, modes: dict[int, QHeaderView.ResizeMode]
) -> None:
    header = table.horizontalHeader()
    for column, mode in modes.items():
        header.setSectionResizeMode(column, mode)


def set_row(table: QTableWidget, row: int, values: list[Any], status: str = "") -> None:
    for column, value in enumerate(values):
        item = QTableWidgetItem("" if value is None else str(value))
        if column == 0 and status:
            item.setForeground(QColor(theme.status_color(status)))
        table.setItem(row, column, item)


class HistoryTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._application_rows: list[dict[str, Any]] = []
        self._run_rows: list[dict[str, Any]] = []
        self._run_item_rows: list[dict[str, Any]] = []
        self._scheduled_rows: list[dict[str, Any]] = []
        self._apps_page = 1
        self._runs_page = 1
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._build_ui()
        self._connect()
        self.refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        self.inner = QTabWidget()
        self.inner.addTab(self._build_applications_page(), "Applications")
        self.inner.addTab(self._build_runs_page(), "Runs")
        self.inner.addTab(self._build_scheduled_page(), "Scheduled")
        layout.addWidget(self.inner)

        self.status_label = QLabel("")
        self.status_label.setProperty("muted", True)
        layout.addWidget(self.status_label)

    def _build_applications_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        filters = QHBoxLayout()
        filters.setSpacing(10)
        self.status_filter = QComboBox()
        self.status_filter.addItem("All statuses", "")
        for status in ("sent", "dry_run", "skipped"):
            self.status_filter.addItem(status, status)
        self.stage_filter = QComboBox()
        self.stage_filter.addItem("All stages", "")
        for stage in PIPELINE_STAGES:
            self.stage_filter.addItem(stage.replace("_", " ").title(), stage)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search company, role, recipient, subject or notes…")
        self.search_edit.setClearButtonEnabled(True)
        self.follow_up_check = QCheckBox("Follow-ups due")
        self.follow_up_check.setToolTip("Show open applications whose follow-up date has arrived")
        filters.addWidget(self.status_filter)
        filters.addWidget(self.stage_filter)
        filters.addWidget(self.search_edit, 1)
        filters.addWidget(self.follow_up_check)
        layout.addLayout(filters)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.apps_stats_label = QLabel("")
        self.apps_stats_label.setProperty("muted", True)
        self.check_replies_btn = QPushButton("Check replies")
        self.check_replies_btn.setToolTip(
            "Scan the Gmail Inbox over IMAP and mark matching applications as replied"
        )
        self.export_apps_btn = QPushButton("Export…")
        self.clear_apps_btn = QPushButton("Clear all…")
        self.clear_apps_btn.setProperty("danger", True)
        self.clear_apps_btn.setToolTip("Delete every application record (allows resending to everyone)")
        self.refresh_apps_btn = QPushButton("Refresh")
        actions.addWidget(self.apps_stats_label, 1)
        actions.addWidget(self.check_replies_btn)
        actions.addWidget(self.export_apps_btn)
        actions.addWidget(self.clear_apps_btn)
        actions.addWidget(self.refresh_apps_btn)
        layout.addLayout(actions)

        apps_pager = QHBoxLayout()
        apps_pager.setSpacing(8)
        self.apps_prev_btn = QPushButton("‹ Prev")
        self.apps_next_btn = QPushButton("Next ›")
        self.apps_page_label = QLabel("")
        self.apps_page_label.setProperty("muted", True)
        apps_pager.addWidget(self.apps_prev_btn)
        apps_pager.addWidget(self.apps_next_btn)
        apps_pager.addStretch(1)
        apps_pager.addWidget(self.apps_page_label)
        layout.addLayout(apps_pager)

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        self.apps_table = make_table(
            ["Date", "Company", "Role", "Recipient", "Score", "Status", "Stage"]
        )
        set_column_modes(
            self.apps_table,
            {
                0: QHeaderView.ResizeMode.ResizeToContents,
                1: QHeaderView.ResizeMode.Stretch,
                2: QHeaderView.ResizeMode.Stretch,
                3: QHeaderView.ResizeMode.Stretch,
                4: QHeaderView.ResizeMode.ResizeToContents,
                5: QHeaderView.ResizeMode.ResizeToContents,
                6: QHeaderView.ResizeMode.ResizeToContents,
            },
        )
        splitter.addWidget(self.apps_table)

        details = QGroupBox("Selected application")
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(14, 14, 14, 14)
        details_layout.setSpacing(8)

        subject_row = QHBoxLayout()
        subject_row.addWidget(QLabel("Subject"))
        subject_row.addStretch(1)
        self.copy_subject_btn = QPushButton("Copy")
        self.copy_subject_btn.setFixedWidth(72)
        subject_row.addWidget(self.copy_subject_btn)
        details_layout.addLayout(subject_row)
        self.app_subject = QLineEdit()
        self.app_subject.setReadOnly(True)
        details_layout.addWidget(self.app_subject)

        body_row = QHBoxLayout()
        body_row.addWidget(QLabel("Body"))
        body_row.addStretch(1)
        self.copy_body_btn = QPushButton("Copy")
        self.copy_body_btn.setFixedWidth(72)
        body_row.addWidget(self.copy_body_btn)
        details_layout.addLayout(body_row)
        self.app_body = QPlainTextEdit()
        self.app_body.setReadOnly(True)
        details_layout.addWidget(self.app_body, 1)

        tracking = QGroupBox("Tracking")
        tracking_layout = QVBoxLayout(tracking)
        tracking_layout.setContentsMargins(10, 10, 10, 10)
        tracking_layout.setSpacing(6)

        tracking_row = QHBoxLayout()
        tracking_row.addWidget(QLabel("Stage:"))
        self.stage_combo = QComboBox()
        for stage in PIPELINE_STAGES:
            self.stage_combo.addItem(stage.replace("_", " ").title(), stage)
        tracking_row.addWidget(self.stage_combo)
        self.follow_up_enabled = QCheckBox("Follow-up:")
        self.follow_up_date = QDateEdit()
        self.follow_up_date.setCalendarPopup(True)
        self.follow_up_date.setDisplayFormat("yyyy-MM-dd")
        self.follow_up_date.setDate(QDate.currentDate())
        self.follow_up_date.setEnabled(False)
        tracking_row.addWidget(self.follow_up_enabled)
        tracking_row.addWidget(self.follow_up_date)
        tracking_row.addStretch(1)
        self.save_tracking_btn = QPushButton("Save tracking")
        tracking_row.addWidget(self.save_tracking_btn)
        tracking_layout.addLayout(tracking_row)

        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText("Notes (interview dates, contacts, next steps…)")
        self.notes_edit.setMaximumHeight(70)
        tracking_layout.addWidget(self.notes_edit)
        details_layout.addWidget(tracking)

        mark_row = QHBoxLayout()
        mark_row.setSpacing(8)
        self.mark_sent_btn = QPushButton("Mark as sent")
        self.mark_sent_btn.setToolTip(
            "Use this if the email was sent but not recorded; it will be skipped in future runs"
        )
        self.delete_app_btn = QPushButton("Delete record")
        self.delete_app_btn.setProperty("danger", True)
        self.delete_app_btn.setToolTip("Delete this record so the address can be emailed again")
        mark_row.addWidget(self.mark_sent_btn)
        mark_row.addWidget(self.delete_app_btn)
        self.suppress_btn = QPushButton("Suppress recipient")
        self.suppress_btn.setToolTip("Never contact this address again")
        mark_row.addWidget(self.suppress_btn)
        mark_row.addStretch(1)
        details_layout.addLayout(mark_row)

        splitter.addWidget(details)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([760, 420])
        layout.addWidget(splitter, 1)
        return page

    def _build_runs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.run_status_filter = QComboBox()
        self.run_status_filter.addItem("All statuses", "")
        for status in ("completed", "cancelled", "failed", "running"):
            self.run_status_filter.addItem(status, status)
        self.export_run_items_btn = QPushButton("Export run items…")
        self.reuse_run_btn = QPushButton("Reuse settings")
        self.reuse_run_btn.setToolTip(
            "Load this run's resume, CSV, model and score into the Run tab"
        )
        self.refresh_runs_btn = QPushButton("Refresh")
        toolbar.addWidget(self.run_status_filter)
        toolbar.addStretch(1)
        toolbar.addWidget(self.reuse_run_btn)
        toolbar.addWidget(self.export_run_items_btn)
        toolbar.addWidget(self.refresh_runs_btn)
        layout.addLayout(toolbar)

        runs_pager = QHBoxLayout()
        runs_pager.setSpacing(8)
        self.runs_prev_btn = QPushButton("‹ Prev")
        self.runs_next_btn = QPushButton("Next ›")
        self.runs_page_label = QLabel("")
        self.runs_page_label.setProperty("muted", True)
        runs_pager.addWidget(self.runs_prev_btn)
        runs_pager.addWidget(self.runs_next_btn)
        runs_pager.addStretch(1)
        runs_pager.addWidget(self.runs_page_label)
        layout.addLayout(runs_pager)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        self.runs_table = make_table(
            ["Started", "Mode", "Min score", "Model", "Evaluated", "Sent", "Dry-run", "Skipped", "Status"]
        )
        set_column_modes(
            self.runs_table,
            {
                0: QHeaderView.ResizeMode.ResizeToContents,
                1: QHeaderView.ResizeMode.ResizeToContents,
                2: QHeaderView.ResizeMode.ResizeToContents,
                3: QHeaderView.ResizeMode.Stretch,
                4: QHeaderView.ResizeMode.ResizeToContents,
                5: QHeaderView.ResizeMode.ResizeToContents,
                6: QHeaderView.ResizeMode.ResizeToContents,
                7: QHeaderView.ResizeMode.ResizeToContents,
                8: QHeaderView.ResizeMode.ResizeToContents,
            },
        )
        splitter.addWidget(self.runs_table)

        items_group = QGroupBox("Run items")
        items_layout = QVBoxLayout(items_group)
        items_layout.setContentsMargins(12, 12, 12, 12)
        items_layout.setSpacing(8)
        self.run_items_table = make_table(["Company", "Role", "Recipient", "Score", "Status"])
        set_column_modes(
            self.run_items_table,
            {
                0: QHeaderView.ResizeMode.Stretch,
                1: QHeaderView.ResizeMode.Stretch,
                2: QHeaderView.ResizeMode.Stretch,
                3: QHeaderView.ResizeMode.ResizeToContents,
                4: QHeaderView.ResizeMode.ResizeToContents,
            },
        )
        items_layout.addWidget(self.run_items_table, 1)

        item_header = QHBoxLayout()
        item_header.addWidget(QLabel("Selected item"))
        item_header.addStretch(1)
        self.copy_item_btn = QPushButton("Copy")
        self.copy_item_btn.setFixedWidth(72)
        item_header.addWidget(self.copy_item_btn)
        items_layout.addLayout(item_header)

        self.run_item_details = QPlainTextEdit()
        self.run_item_details.setReadOnly(True)
        self.run_item_details.setPlaceholderText("Select a run item to inspect its draft or error.")
        items_layout.addWidget(self.run_item_details)

        splitter.addWidget(items_group)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([300, 420])
        layout.addWidget(splitter, 1)
        return page

    def _build_scheduled_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(QLabel("Scheduled runs start automatically while the app is open."))
        toolbar.addStretch(1)
        self.cancel_schedule_btn = QPushButton("Cancel selected")
        self.cancel_schedule_btn.setProperty("danger", True)
        self.refresh_schedules_btn = QPushButton("Refresh")
        toolbar.addWidget(self.cancel_schedule_btn)
        toolbar.addWidget(self.refresh_schedules_btn)
        layout.addLayout(toolbar)

        self.scheduled_table = make_table(["When", "Mode", "Send", "Status", "Created"])
        set_column_modes(
            self.scheduled_table,
            {
                0: QHeaderView.ResizeMode.ResizeToContents,
                1: QHeaderView.ResizeMode.ResizeToContents,
                2: QHeaderView.ResizeMode.ResizeToContents,
                3: QHeaderView.ResizeMode.ResizeToContents,
                4: QHeaderView.ResizeMode.Stretch,
            },
        )
        layout.addWidget(self.scheduled_table, 1)
        return page

    def _connect(self) -> None:
        self.refresh_apps_btn.clicked.connect(self._refresh_applications)
        self.refresh_runs_btn.clicked.connect(self._refresh_runs)
        self.status_filter.currentIndexChanged.connect(self._reset_apps_page)
        self.stage_filter.currentIndexChanged.connect(self._reset_apps_page)
        self.follow_up_check.toggled.connect(self._reset_apps_page)
        self.follow_up_enabled.toggled.connect(self.follow_up_date.setEnabled)
        self.save_tracking_btn.clicked.connect(self._save_tracking)
        self.apps_prev_btn.clicked.connect(self._apps_previous_page)
        self.apps_next_btn.clicked.connect(self._apps_next_page)
        self.runs_prev_btn.clicked.connect(self._runs_previous_page)
        self.runs_next_btn.clicked.connect(self._runs_next_page)
        self.run_status_filter.currentIndexChanged.connect(self._reset_runs_page)
        self.search_edit.textChanged.connect(lambda _: self._search_timer.start())
        self._search_timer.timeout.connect(self._reset_apps_page)
        self.export_apps_btn.clicked.connect(self._export_applications)
        self.check_replies_btn.clicked.connect(self._check_replies)
        self.export_run_items_btn.clicked.connect(self._export_run_items)
        self.reuse_run_btn.clicked.connect(self._reuse_run_settings)
        self.refresh_schedules_btn.clicked.connect(self._refresh_scheduled)
        self.cancel_schedule_btn.clicked.connect(self._cancel_schedule)
        self.copy_subject_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self.app_subject.text())
        )
        self.copy_body_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self.app_body.toPlainText())
        )
        self.copy_item_btn.clicked.connect(
            lambda: QApplication.clipboard().setText(self.run_item_details.toPlainText())
        )
        self.mark_sent_btn.clicked.connect(self._mark_selected_sent)
        self.suppress_btn.clicked.connect(self._suppress_selected)
        self.delete_app_btn.clicked.connect(self._delete_selected_application)
        self.clear_apps_btn.clicked.connect(self._clear_all_applications)
        self.apps_table.itemSelectionChanged.connect(self._show_application_details)
        self.runs_table.itemSelectionChanged.connect(self._load_run_items)
        self.run_items_table.itemSelectionChanged.connect(self._show_run_item_details)
        self.context.runFinished.connect(self.refresh)
        self.context.settingChanged.connect(self._on_setting_changed)

    def _on_setting_changed(self, name: str) -> None:
        if name in {"db_path", "theme"}:
            self.refresh()

    # -- refresh ----------------------------------------------------------
    def refresh(self) -> None:
        self._refresh_applications()
        self._refresh_runs()
        self._refresh_scheduled()

    def refresh_schedules(self) -> None:
        self._refresh_scheduled()

    def _refresh_applications(self) -> None:
        previous_id = self._selected_application_id()
        status = self.status_filter.currentData() or None
        stage = self.stage_filter.currentData() or None
        search = self.search_edit.text().strip() or None
        follow_up_due = self.follow_up_check.isChecked()
        try:
            conn = self.context.applications()
            total = count_applications(
                conn,
                status=status,
                stage=stage,
                search=search,
                follow_up_due=follow_up_due,
            )
            max_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            self._apps_page = min(max(1, self._apps_page), max_page)
            rows = list_applications(
                conn,
                status=status,
                stage=stage,
                search=search,
                follow_up_due=follow_up_due,
                limit=PAGE_SIZE,
                offset=(self._apps_page - 1) * PAGE_SIZE,
            )
            counts = application_status_counts(conn)
            due = count_follow_ups_due(conn)
        except Exception as exc:  # noqa: BLE001 - show DB problems inline
            self._application_rows = []
            self.apps_table.setRowCount(0)
            self.status_label.setText(f"Could not read applications: {exc}")
            return

        self._application_rows = rows
        self.apps_table.setUpdatesEnabled(False)
        try:
            self.apps_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                set_row(
                    self.apps_table,
                    index,
                    [
                        format_timestamp(row.get("applied_at")),
                        row.get("company"),
                        row.get("role"),
                        row.get("recipient_email"),
                        row.get("fit_score"),
                        row.get("status"),
                        row.get("stage") or "applied",
                    ],
                    status=str(row.get("status", "")),
                )
        finally:
            self.apps_table.setUpdatesEnabled(True)

        self._clear_details()
        all_time = sum(counts.values())
        self.apps_stats_label.setText(
            f"All time: {all_time} · sent {counts.get('sent', 0)} · "
            f"dry-run {counts.get('dry_run', 0)} · skipped {counts.get('skipped', 0)} · "
            f"follow-ups due {due}"
        )
        self.apps_page_label.setText(
            f"Page {self._apps_page} of {max_page} · {total} record(s)"
        )
        self.apps_prev_btn.setEnabled(self._apps_page > 1)
        self.apps_next_btn.setEnabled(self._apps_page < max_page)
        self.status_label.setText(f"{len(rows)} application(s) shown.")
        if previous_id is not None:
            for index, row in enumerate(rows):
                if row.get("id") == previous_id:
                    self.apps_table.selectRow(index)
                    break

    def _refresh_runs(self) -> None:
        previous_id = self._selected_run_id()
        status = self.run_status_filter.currentData() or None
        try:
            total = database.count_runs(self.context.history, status=status)
            max_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            self._runs_page = min(max(1, self._runs_page), max_page)
            rows = database.list_runs(
                self.context.history,
                limit=PAGE_SIZE,
                status=status,
                offset=(self._runs_page - 1) * PAGE_SIZE,
            )
        except Exception as exc:  # noqa: BLE001
            self._run_rows = []
            self.runs_table.setRowCount(0)
            self.status_label.setText(f"Could not read runs: {exc}")
            return

        self._run_rows = rows
        self.runs_table.setUpdatesEnabled(False)
        try:
            self.runs_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                set_row(
                    self.runs_table,
                    index,
                    [
                        format_timestamp(row.get("started_at")),
                        row.get("mode"),
                        row.get("min_score"),
                        row.get("model"),
                        row.get("evaluated"),
                        row.get("sent"),
                        row.get("dry_run"),
                        row.get("skipped"),
                        row.get("status"),
                    ],
                    status=str(row.get("status", "")),
                )
        finally:
            self.runs_table.setUpdatesEnabled(True)
        self.run_items_table.setRowCount(0)
        self.run_item_details.clear()
        self.runs_page_label.setText(f"Page {self._runs_page} of {max_page} · {total} run(s)")
        self.runs_prev_btn.setEnabled(self._runs_page > 1)
        self.runs_next_btn.setEnabled(self._runs_page < max_page)

        if previous_id is not None:
            for index, row in enumerate(rows):
                if row.get("id") == previous_id:
                    self.runs_table.selectRow(index)
                    break

    def _refresh_scheduled(self) -> None:
        try:
            rows = database.list_scheduled_runs(self.context.history)
        except Exception as exc:  # noqa: BLE001
            self._scheduled_rows = []
            self.scheduled_table.setRowCount(0)
            self.status_label.setText(f"Could not read scheduled runs: {exc}")
            return
        self._scheduled_rows = rows
        self.scheduled_table.setUpdatesEnabled(False)
        try:
            self.scheduled_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                try:
                    options = json.loads(row.get("options_json") or "{}")
                except (TypeError, ValueError):
                    options = {}
                send = bool(options.get("send")) if isinstance(options, dict) else False
                set_row(
                    self.scheduled_table,
                    index,
                    [
                        format_timestamp(row.get("run_at")),
                        "send" if send else "dry-run",
                        "yes" if send else "no",
                        row.get("status"),
                        format_timestamp(row.get("created_at")),
                    ],
                    status=str(row.get("status", "")),
                )
        finally:
            self.scheduled_table.setUpdatesEnabled(True)

    def _cancel_schedule(self) -> None:
        index = self._selected_table_row(self.scheduled_table)
        if index < 0 or index >= len(self._scheduled_rows):
            QMessageBox.information(self, "Schedule", "Select a scheduled run first.")
            return
        row = self._scheduled_rows[index]
        if row.get("status") != "pending":
            QMessageBox.information(self, "Schedule", "Only pending schedules can be cancelled.")
            return
        answer = QMessageBox.question(
            self,
            "Cancel schedule",
            f"Cancel the run scheduled for {format_timestamp(row.get('run_at'))}?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        database.cancel_scheduled_run(self.context.history, int(row["id"]))
        self._refresh_scheduled()

    # -- selection helpers ------------------------------------------------
    def _reset_apps_page(self) -> None:
        self._apps_page = 1
        self._refresh_applications()

    def _reset_runs_page(self) -> None:
        self._runs_page = 1
        self._refresh_runs()

    def _apps_previous_page(self) -> None:
        if self._apps_page > 1:
            self._apps_page -= 1
            self._refresh_applications()

    def _apps_next_page(self) -> None:
        self._apps_page += 1
        self._refresh_applications()

    def _runs_previous_page(self) -> None:
        if self._runs_page > 1:
            self._runs_page -= 1
            self._refresh_runs()

    def _runs_next_page(self) -> None:
        self._runs_page += 1
        self._refresh_runs()


    @staticmethod
    def _selected_table_row(table: QTableWidget) -> int:
        rows = {index.row() for index in table.selectedIndexes()}
        return next(iter(rows)) if len(rows) == 1 else -1

    def _selected_application_id(self) -> int | None:
        index = self._selected_table_row(self.apps_table)
        if 0 <= index < len(self._application_rows):
            return self._application_rows[index].get("id")
        return None

    def _selected_run_id(self) -> int | None:
        index = self._selected_table_row(self.runs_table)
        if 0 <= index < len(self._run_rows):
            return self._run_rows[index].get("id")
        return None

    # -- details ----------------------------------------------------------
    def _clear_details(self) -> None:
        self.app_subject.clear()
        self.app_body.clear()
        self.stage_combo.setCurrentIndex(0)
        self.follow_up_enabled.setChecked(False)
        self.follow_up_date.setEnabled(False)
        self.follow_up_date.setDate(QDate.currentDate())
        self.notes_edit.clear()
        self.save_tracking_btn.setEnabled(False)

    def _show_application_details(self) -> None:
        index = self._selected_table_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        row = self._application_rows[index]
        self.app_subject.setText(str(row.get("subject") or ""))
        self.app_body.setPlainText(str(row.get("body") or ""))

        stage = str(row.get("stage") or "applied")
        stage_index = self.stage_combo.findData(stage)
        self.stage_combo.setCurrentIndex(stage_index if stage_index >= 0 else 0)
        follow_up = str(row.get("follow_up_at") or "")
        if follow_up:
            parsed = QDate.fromString(follow_up[:10], "yyyy-MM-dd")
            self.follow_up_enabled.setChecked(True)
            self.follow_up_date.setEnabled(True)
            self.follow_up_date.setDate(parsed if parsed.isValid() else QDate.currentDate())
        else:
            self.follow_up_enabled.setChecked(False)
            self.follow_up_date.setEnabled(False)
            self.follow_up_date.setDate(QDate.currentDate())
        self.notes_edit.setPlainText(str(row.get("notes") or ""))
        self.save_tracking_btn.setEnabled(True)

    def _save_tracking(self) -> None:
        index = self._selected_table_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        row = self._application_rows[index]
        follow_up = (
            self.follow_up_date.date().toString("yyyy-MM-dd")
            if self.follow_up_enabled.isChecked()
            else ""
        )
        try:
            update_application_tracking(
                self.context.applications(),
                int(row["id"]),
                stage=self.stage_combo.currentData(),
                notes=self.notes_edit.toPlainText().strip(),
                follow_up_at=follow_up,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Tracking", str(exc))
            return
        self.status_label.setText("Tracking saved.")
        self._refresh_applications()

    def _load_run_items(self) -> None:
        run_id = self._selected_run_id()
        if run_id is None:
            return
        items = database.get_run_items(self.context.history, int(run_id))
        self._run_item_rows = items
        self.run_items_table.setUpdatesEnabled(False)
        try:
            self.run_items_table.setRowCount(len(items))
            for row_index, item in enumerate(items):
                set_row(
                    self.run_items_table,
                    row_index,
                    [
                        item.get("company"),
                        item.get("role"),
                        item.get("recipient_email"),
                        item.get("fit_score"),
                        item.get("status"),
                    ],
                    status=str(item.get("status", "")),
                )
        finally:
            self.run_items_table.setUpdatesEnabled(True)
        self.run_item_details.clear()

    def _show_run_item_details(self) -> None:
        index = self._selected_table_row(self.run_items_table)
        if index < 0 or index >= len(self._run_item_rows):
            return
        item = self._run_item_rows[index]
        parts = [
            f"Company: {item.get('company') or ''}",
            f"Role: {item.get('role') or ''}",
            f"Recipient: {item.get('recipient_email') or ''}",
            f"Score: {item.get('fit_score') if item.get('fit_score') is not None else ''}",
            f"Status: {item.get('status') or ''}",
        ]
        if item.get("error"):
            parts += ["", f"Error: {item['error']}"]
        if item.get("subject"):
            parts += ["", f"Subject: {item['subject']}"]
        if item.get("body"):
            parts += ["", str(item["body"])]
        self.run_item_details.setPlainText("\n".join(parts))

    def _mark_selected_sent(self) -> None:
        index = self._selected_table_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        row = self._application_rows[index]
        if row.get("status") == "sent":
            QMessageBox.information(
                self, "Mark as sent", "This application is already marked as sent."
            )
            return
        answer = QMessageBox.question(
            self,
            "Mark as sent",
            f"Mark the application to {row.get('recipient_email')} as sent?\n\n"
            "Use this only if the email actually went out. It will be skipped in future runs.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            update_application_status(self.context.applications(), int(row["id"]), "sent")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Mark as sent", str(exc))
            return
        self._refresh_applications()

    def _suppress_selected(self) -> None:
        index = self._selected_table_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        email = str(self._application_rows[index].get("recipient_email") or "")
        if not email:
            return
        answer = QMessageBox.question(
            self,
            "Suppress recipient",
            f"Never contact {email} again?\n\nFuture runs will skip this address.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            add_suppressed(self.context.applications(), email, "Suppressed from history")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Suppress recipient", str(exc))
            return
        self.status_label.setText(f"Suppressed {email}.")

    def _delete_selected_application(self) -> None:
        index = self._selected_table_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        row = self._application_rows[index]
        answer = QMessageBox.question(
            self,
            "Delete record",
            f"Delete the application record for {row.get('recipient_email')}?\n\n"
            "This allows sending to that address again.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_application(self.context.applications(), int(row["id"]))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Delete record", str(exc))
            return
        self._refresh_applications()

    def _clear_all_applications(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear application history",
            "Delete ALL application records?\n\n"
            "This cannot be undone and allows sending to every recipient again "
            "(including addresses already emailed).",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            backups.backup_connection(
                self.context.applications(), "applications", force=True
            )
            removed = clear_applications(self.context.applications())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Clear application history", str(exc))
            return
        self.status_label.setText(f"Deleted {removed} application record(s).")
        self._refresh_applications()

    # -- export -----------------------------------------------------------
    def _check_replies(self) -> None:
        address = (os.environ.get("GMAIL_ADDRESS") or "").strip()
        password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        if not address or not password:
            QMessageBox.information(
                self,
                "Check replies",
                "Reply detection reads the Inbox over IMAP, which needs "
                "GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env "
                "(the Gmail API token cannot be used for IMAP).",
            )
            return
        self.check_replies_btn.setEnabled(False)
        self.status_label.setText("Checking the Gmail Inbox for replies…")
        worker = TaskWorker(
            scan_replies, self.context.settings.db_path, address, password
        )
        worker.signals.result.connect(self._on_replies_result)
        worker.signals.error.connect(self._on_replies_error)
        worker.signals.finished.connect(lambda: self.check_replies_btn.setEnabled(True))
        QThreadPool.globalInstance().start(worker)

    def _on_replies_result(self, result: object) -> None:
        data = result if isinstance(result, dict) else {}
        self.status_label.setText(
            f"Checked {data.get('senders', 0)} sender(s); "
            f"marked {data.get('matched', 0)} application(s) as replied."
        )
        self.refresh()

    def _on_replies_error(self, message: str) -> None:
        self.status_label.setText("Reply check failed.")
        QMessageBox.critical(self, "Check replies", message)

    def _reuse_run_settings(self) -> None:
        run_id = self._selected_run_id()
        if run_id is None:
            QMessageBox.information(self, "Reuse settings", "Select a run first.")
            return
        run = database.get_run(self.context.history, int(run_id))
        if run is None:
            return
        window = self.window()
        run_tab = getattr(window, "run_tab", None)
        tabs = getattr(window, "tabs", None)
        if run_tab is None or tabs is None:
            return
        run_tab.apply_run_config(run)
        tabs.setCurrentWidget(run_tab)

    def _export_applications(self) -> None:
        if not self._application_rows:
            QMessageBox.information(self, "Export", "There are no applications to export.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export applications", "applications.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            count = self.export_applications_to_csv(path)
        except OSError as exc:
            QMessageBox.critical(self, "Export", f"Could not write {path}:\n{exc}")
            return
        self.status_label.setText(f"Exported {count} application(s) to {Path(path).name}.")

    def export_applications_to_csv(self, path: str | Path) -> int:
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=APPLICATION_EXPORT_FIELDS, extrasaction="ignore"
            )
            writer.writeheader()
            for row in self._application_rows:
                writer.writerow(row)
        return len(self._application_rows)

    def _export_run_items(self) -> None:
        if not self._run_item_rows:
            QMessageBox.information(self, "Export", "Select a run with items first.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export run items", "run-items.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            count = self.export_run_items_to_csv(path)
        except OSError as exc:
            QMessageBox.critical(self, "Export", f"Could not write {path}:\n{exc}")
            return
        self.status_label.setText(f"Exported {count} run item(s) to {Path(path).name}.")

    def export_run_items_to_csv(self, path: str | Path) -> int:
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=RUN_ITEM_EXPORT_FIELDS, extrasaction="ignore"
            )
            writer.writeheader()
            for row in self._run_item_rows:
                writer.writerow(row)
        return len(self._run_item_rows)
