"""Tracker page: applications table/Kanban, filters, pagination and detail drawer."""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app import backups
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
from ui.app_state import AppState
from ui.utils import format_timestamp
from ui.widgets import make_button
from ui.widgets.drawer import Drawer
from ui.widgets.empty_state import EmptyState
from ui.widgets.segmented import SegmentedControl
from ui.widgets.status_chip import StatusChip

PAGE_SIZE = 100

STATUS_FILTERS = [
    ("All statuses", ""),
    ("Sent", "sent"),
    ("Dry run", "dry_run"),
    ("Skipped", "skipped"),
]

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


def _stage_title(stage: str) -> str:
    return stage.replace("_", " ").title()


class _KanbanCard(QFrame):
    """Small clickable card used in the Kanban view."""

    clicked = Signal()

    def __init__(
        self,
        company: str,
        role: str,
        subtitle: str,
        status: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("profileCard", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"Application: {company} — {role}")
        self.setToolTip(f"{company} — {role}\n{subtitle}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(3)
        company_label = QLabel(company or "(no company)", self)
        company_label.setStyleSheet("font-weight: 600;")
        company_label.setWordWrap(True)
        role_label = QLabel(role or "", self)
        role_label.setProperty("role", "meta")
        role_label.setWordWrap(True)
        layout.addWidget(company_label)
        if role:
            layout.addWidget(role_label)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(6)
        when = QLabel(subtitle, self)
        when.setProperty("role", "meta")
        bottom.addWidget(when, 1)
        chip = StatusChip(status=status, parent=self)
        chip.setProperty("chip", True)
        bottom.addWidget(chip, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(bottom)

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


class TrackerPage(QWidget):
    """Applications tracker with filters, pagination, table/Kanban and detail drawer."""

    navigateRequested = Signal(str)

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self._application_rows: list[dict[str, Any]] = []
        self._apps_page = 1
        self._status_filter = ""
        self._stage_filter = ""
        self._follow_up_only = False
        self._view_mode = "table"
        self._refreshing = False
        self._selected_id: int | None = None
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._build_ui()
        self._connect()
        self.refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel("Tracker", self)
        title.setProperty("role", "title")
        layout.addWidget(title)
        subtitle = QLabel(
            "Every application the bot evaluated or sent. Track replies, follow-ups and next steps.",
            self,
        )
        subtitle.setProperty("role", "meta")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # Toolbar row -------------------------------------------------------
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search company, role, recipient, subject or notes…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setAccessibleName("Search applications")
        toolbar.addWidget(self.search_edit, 1)

        self.view_segmented = SegmentedControl(
            [("Table", "table"), ("Kanban", "kanban")],
            self,
            accessible_name="Tracker view",
            current="table",
        )
        toolbar.addWidget(self.view_segmented)

        self.refresh_apps_btn = QToolButton(self)
        self.refresh_apps_btn.setText("⟳")
        self.refresh_apps_btn.setProperty("iconButton", True)
        self.refresh_apps_btn.setToolTip("Refresh applications")
        self.refresh_apps_btn.setAccessibleName("Refresh applications")
        self.refresh_apps_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar.addWidget(self.refresh_apps_btn)

        self.check_replies_btn = make_button(
            "Check replies",
            tooltip="Scan the Gmail Inbox over IMAP and mark matching applications as replied",
        )
        self.export_apps_btn = make_button(
            "Export", tooltip="Export the applications currently shown to a CSV file"
        )
        self.overflow_btn = QToolButton(self)
        self.overflow_btn.setText("⋯")
        self.overflow_btn.setProperty("iconButton", True)
        self.overflow_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overflow_btn.setToolTip("More actions")
        self.overflow_btn.setAccessibleName("More tracker actions")
        self.overflow_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._overflow_menu = QMenu(self.overflow_btn)
        self.clear_apps_btn = QAction("Clear all…", self)
        self.clear_apps_btn.setToolTip(
            "Delete every application record (allows resending to everyone)"
        )
        self.clear_apps_btn.triggered.connect(self._clear_all_applications)
        self._overflow_menu.addAction(self.clear_apps_btn)
        self.overflow_btn.setMenu(self._overflow_menu)
        toolbar.addWidget(self.check_replies_btn)
        toolbar.addWidget(self.export_apps_btn)
        toolbar.addWidget(self.overflow_btn)
        layout.addLayout(toolbar)

        # Status chips + follow-up + summary --------------------------------
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)
        self._status_chips: dict[str, QPushButton] = {}
        for label, value in STATUS_FILTERS:
            chip = self._make_filter_chip(
                label, f"Filter by status: {label}", checked=value == ""
            )
            chip.clicked.connect(lambda _checked=False, v=value: self._set_status_filter(v))
            self._status_chips[value] = chip
            status_row.addWidget(chip)
        self.follow_up_chip = self._make_filter_chip(
            "Follow-ups due",
            "Show open applications whose follow-up date has arrived",
            checked=False,
        )
        self.follow_up_chip.setToolTip(
            "Show open applications whose follow-up date has arrived"
        )
        self.follow_up_chip.toggled.connect(self._set_follow_up_only)
        status_row.addWidget(self.follow_up_chip)
        status_row.addStretch(1)
        self.apps_stats_label = QLabel("", self)
        self.apps_stats_label.setProperty("role", "meta")
        status_row.addWidget(self.apps_stats_label)
        layout.addLayout(status_row)

        # Stage chips -------------------------------------------------------
        stage_row = QHBoxLayout()
        stage_row.setContentsMargins(0, 0, 0, 0)
        stage_row.setSpacing(6)
        self._stage_chips: dict[str, QPushButton] = {}
        all_stage_chip = self._make_filter_chip(
            "All stages", "Filter by stage: All stages", checked=True
        )
        all_stage_chip.clicked.connect(lambda _checked=False: self._set_stage_filter(""))
        self._stage_chips[""] = all_stage_chip
        stage_row.addWidget(all_stage_chip)
        for stage in PIPELINE_STAGES:
            chip = self._make_filter_chip(
                _stage_title(stage), f"Filter by stage: {_stage_title(stage)}"
            )
            chip.clicked.connect(lambda _checked=False, s=stage: self._set_stage_filter(s))
            self._stage_chips[stage] = chip
            stage_row.addWidget(chip)
        stage_row.addStretch(1)
        layout.addLayout(stage_row)

        # Pager -------------------------------------------------------------
        pager = QHBoxLayout()
        pager.setContentsMargins(0, 0, 0, 0)
        pager.setSpacing(8)
        self.apps_prev_btn = make_button("‹ Prev", "ghost", tooltip="Previous page")
        self.apps_next_btn = make_button("Next ›", "ghost", tooltip="Next page")
        self.apps_page_label = QLabel("", self)
        self.apps_page_label.setProperty("role", "meta")
        pager.addWidget(self.apps_prev_btn)
        pager.addWidget(self.apps_next_btn)
        pager.addStretch(1)
        pager.addWidget(self.apps_page_label)
        layout.addLayout(pager)

        # Table -------------------------------------------------------------
        self.apps_table = QTableWidget(0, 7, self)
        self.apps_table.setHorizontalHeaderLabels(
            ["Date", "Company", "Role", "Recipient", "Score", "Status", "Stage"]
        )
        self.apps_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.apps_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.apps_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.apps_table.setAlternatingRowColors(True)
        self.apps_table.setWordWrap(False)
        self.apps_table.setShowGrid(False)
        self.apps_table.verticalHeader().setVisible(False)
        self.apps_table.verticalHeader().setDefaultSectionSize(38)
        self.apps_table.setToolTip("Click a row to open the application details")
        self.apps_table.setAccessibleName("Applications table")
        header = self.apps_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)

        table_page = QWidget(self)
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.apps_table)

        # Kanban ------------------------------------------------------------
        self.kanban_scroll = QScrollArea(self)
        self.kanban_scroll.setWidgetResizable(True)
        self.kanban_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.kanban_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.kanban_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.kanban_content = QWidget(self.kanban_scroll)
        self.kanban_layout = QHBoxLayout(self.kanban_content)
        self.kanban_layout.setContentsMargins(0, 0, 0, 0)
        self.kanban_layout.setSpacing(12)
        self.kanban_scroll.setWidget(self.kanban_content)
        self._kanban_columns: dict[str, QFrame] = {}

        # Empty state -------------------------------------------------------
        self.empty_state = EmptyState(
            "No applications yet",
            "Applications appear here after a campaign evaluates jobs or sends emails.",
            icon="▤",
            action_text="Go to Campaign",
            on_action=lambda: self.navigateRequested.emit("campaign"),
            parent=self,
        )

        self.view_stack = QStackedWidget(self)
        self._table_page = table_page
        self.view_stack.addWidget(table_page)
        self.view_stack.addWidget(self.kanban_scroll)
        self.view_stack.addWidget(self.empty_state)
        layout.addWidget(self.view_stack, 1)

        self.status_label = QLabel("", self)
        self.status_label.setProperty("role", "meta")
        layout.addWidget(self.status_label)

        self._build_drawer()

    def _make_filter_chip(self, text: str, accessible_name: str, *, checked: bool = False) -> QPushButton:
        chip = QPushButton(text, self)
        chip.setCheckable(True)
        chip.setChecked(checked)
        chip.setProperty("filterChip", True)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        chip.setAccessibleName(accessible_name)
        return chip

    def _build_drawer(self) -> None:
        self.drawer = Drawer(self, "Application details", width=460)

        summary_row = QHBoxLayout()
        summary_row.setContentsMargins(0, 0, 0, 0)
        summary_row.setSpacing(8)
        self.drawer_title_label = QLabel("", self.drawer)
        self.drawer_title_label.setWordWrap(True)
        self.drawer_title_label.setStyleSheet("font-weight: 600;")
        summary_row.addWidget(self.drawer_title_label, 1)
        self.drawer_status_chip = StatusChip("", neutral=True, parent=self.drawer)
        summary_row.addWidget(self.drawer_status_chip, 0, Qt.AlignmentFlag.AlignTop)
        self.drawer.add_layout(summary_row)

        # Subject -----------------------------------------------------------
        subject_header = QHBoxLayout()
        subject_header.setContentsMargins(0, 0, 0, 0)
        subject_caption = QLabel("Subject", self.drawer)
        subject_caption.setProperty("fieldLabel", True)
        subject_header.addWidget(subject_caption)
        subject_header.addStretch(1)
        self.copy_subject_btn = make_button(
            "Copy", "ghost", tooltip="Copy the email subject", accessible_name="Copy subject"
        )
        subject_header.addWidget(self.copy_subject_btn)
        self.drawer.add_layout(subject_header)
        self.app_subject = QLineEdit(self.drawer)
        self.app_subject.setReadOnly(True)
        self.app_subject.setAccessibleName("Email subject")
        self.drawer.add_widget(self.app_subject)

        # Body --------------------------------------------------------------
        body_header = QHBoxLayout()
        body_header.setContentsMargins(0, 0, 0, 0)
        body_caption = QLabel("Body", self.drawer)
        body_caption.setProperty("fieldLabel", True)
        body_header.addWidget(body_caption)
        body_header.addStretch(1)
        self.copy_body_btn = make_button(
            "Copy", "ghost", tooltip="Copy the email body", accessible_name="Copy body"
        )
        body_header.addWidget(self.copy_body_btn)
        self.drawer.add_layout(body_header)
        self.app_body = QPlainTextEdit(self.drawer)
        self.app_body.setReadOnly(True)
        self.app_body.setMinimumHeight(150)
        self.app_body.setAccessibleName("Email body")
        self.drawer.add_widget(self.app_body)

        # Tracking ----------------------------------------------------------
        tracking_header = QLabel("Tracking", self.drawer)
        tracking_header.setProperty("role", "section")
        self.drawer.add_widget(tracking_header)

        stage_row = QHBoxLayout()
        stage_row.setContentsMargins(0, 0, 0, 0)
        stage_row.setSpacing(8)
        stage_caption = QLabel("Stage", self.drawer)
        stage_caption.setProperty("fieldLabel", True)
        stage_row.addWidget(stage_caption)
        stage_row.addStretch(1)
        self.stage_combo = QComboBox(self.drawer)
        self.stage_combo.setAccessibleName("Application stage")
        for stage in PIPELINE_STAGES:
            self.stage_combo.addItem(_stage_title(stage), stage)
        stage_row.addWidget(self.stage_combo)
        self.drawer.add_layout(stage_row)

        follow_row = QHBoxLayout()
        follow_row.setContentsMargins(0, 0, 0, 0)
        follow_row.setSpacing(8)
        self.follow_up_enabled = QCheckBox("Follow-up date", self.drawer)
        self.follow_up_enabled.setToolTip("Remind me to follow up on this application")
        self.follow_up_date = QDateEdit(self.drawer)
        self.follow_up_date.setCalendarPopup(True)
        self.follow_up_date.setDisplayFormat("yyyy-MM-dd")
        self.follow_up_date.setDate(QDate.currentDate())
        self.follow_up_date.setEnabled(False)
        self.follow_up_date.setAccessibleName("Follow-up date")
        follow_row.addWidget(self.follow_up_enabled)
        follow_row.addWidget(self.follow_up_date)
        follow_row.addStretch(1)
        self.drawer.add_layout(follow_row)

        notes_caption = QLabel("Notes", self.drawer)
        notes_caption.setProperty("fieldLabel", True)
        self.drawer.add_widget(notes_caption)
        self.notes_edit = QPlainTextEdit(self.drawer)
        self.notes_edit.setPlaceholderText("Interview dates, contacts, next steps…")
        self.notes_edit.setMaximumHeight(96)
        self.notes_edit.setAccessibleName("Application notes")
        self.drawer.add_widget(self.notes_edit)

        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.addStretch(1)
        self.save_tracking_btn = make_button(
            "Save tracking", "secondary", tooltip="Save stage, follow-up date and notes"
        )
        self.save_tracking_btn.setEnabled(False)
        save_row.addWidget(self.save_tracking_btn)
        self.drawer.add_layout(save_row)
        self.drawer.add_stretch(1)

        # Footer actions ----------------------------------------------------
        self.mark_sent_btn = make_button(
            "Mark as sent",
            tooltip="Use this if the email was sent but not recorded; it will be skipped in future runs",
        )
        self.actions_btn = QToolButton(self.drawer)
        self.actions_btn.setText("⋯")
        self.actions_btn.setProperty("iconButton", True)
        self.actions_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.actions_btn.setToolTip("More actions")
        self.actions_btn.setAccessibleName("More application actions")
        self.actions_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._actions_menu = QMenu(self.actions_btn)
        self.suppress_btn = QAction("Suppress recipient", self)
        self.suppress_btn.setToolTip("Never contact this address again")
        self.suppress_btn.triggered.connect(self._suppress_selected)
        self.delete_app_btn = QAction("Delete record", self)
        self.delete_app_btn.setToolTip(
            "Delete this record so the address can be emailed again"
        )
        self.delete_app_btn.triggered.connect(self._delete_selected_application)
        self._actions_menu.addAction(self.suppress_btn)
        self._actions_menu.addAction(self.delete_app_btn)
        self.actions_btn.setMenu(self._actions_menu)
        self.drawer.add_footer_widget(self.mark_sent_btn)
        self.drawer.add_footer_stretch()
        self.drawer.add_footer_widget(self.actions_btn)

    def _connect(self) -> None:
        self.refresh_apps_btn.clicked.connect(self._refresh_applications)
        self.search_edit.textChanged.connect(lambda _text: self._search_timer.start())
        self._search_timer.timeout.connect(self._reset_apps_page)
        self.apps_prev_btn.clicked.connect(self._apps_previous_page)
        self.apps_next_btn.clicked.connect(self._apps_next_page)
        self.view_segmented.changed.connect(self._on_view_changed)
        self.check_replies_btn.clicked.connect(self._check_replies)
        self.export_apps_btn.clicked.connect(self._export_applications)
        self.apps_table.itemSelectionChanged.connect(self._on_selection_changed)
        self.apps_table.cellClicked.connect(lambda _row, _col: self._open_drawer_for_selection())
        self.apps_table.itemActivated.connect(lambda _item: self._open_drawer_for_selection())
        self.follow_up_enabled.toggled.connect(self.follow_up_date.setEnabled)
        self.save_tracking_btn.clicked.connect(self._save_tracking)
        self.mark_sent_btn.clicked.connect(self._mark_selected_sent)
        self.copy_subject_btn.clicked.connect(
            lambda: self._copy_text(self.app_subject.text())
        )
        self.copy_body_btn.clicked.connect(
            lambda: self._copy_text(self.app_body.toPlainText())
        )
        self.state.dataChanged.connect(self.refresh)
        self.state.settingChanged.connect(self._on_setting_changed)

    def _on_setting_changed(self, name: str) -> None:
        if name in {"db_path", "theme"}:
            self.refresh()

    @staticmethod
    def _copy_text(text: str) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)

    # -- filters ----------------------------------------------------------
    def _set_status_filter(self, value: str) -> None:
        self._status_filter = value
        for key, chip in self._status_chips.items():
            chip.setChecked(key == value)
        self._reset_apps_page()

    def _set_stage_filter(self, value: str) -> None:
        self._stage_filter = value
        for key, chip in self._stage_chips.items():
            chip.setChecked(key == value)
        self._reset_apps_page()

    def _set_follow_up_only(self, checked: bool) -> None:
        self._follow_up_only = bool(checked)
        self._reset_apps_page()

    def _clear_filters(self) -> None:
        sender = self.sender()
        self._status_filter = ""
        self._stage_filter = ""
        self._follow_up_only = False
        for key, chip in self._status_chips.items():
            chip.blockSignals(True)
            chip.setChecked(key == "")
            chip.blockSignals(False)
        for key, chip in self._stage_chips.items():
            chip.blockSignals(True)
            chip.setChecked(key == "")
            chip.blockSignals(False)
        self.follow_up_chip.blockSignals(True)
        self.follow_up_chip.setChecked(False)
        self.follow_up_chip.blockSignals(False)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._search_timer.stop()
        self._apps_page = 1
        self._refresh_applications()
        if sender is not None:
            self.search_edit.setFocus()

    def _on_view_changed(self, data: object) -> None:
        self._view_mode = "kanban" if data == "kanban" else "table"
        self._show_current_view()

    def _show_current_view(self) -> None:
        if not self._application_rows:
            self.view_stack.setCurrentWidget(self.empty_state)
            return
        if self._view_mode == "kanban":
            self.view_stack.setCurrentWidget(self.kanban_scroll)
        else:
            self.view_stack.setCurrentWidget(self._table_page)

    # -- refresh ----------------------------------------------------------
    def refresh(self) -> None:
        self._refresh_applications()

    def _reset_apps_page(self) -> None:
        self._apps_page = 1
        self._refresh_applications()

    def _apps_previous_page(self) -> None:
        if self._apps_page > 1:
            self._apps_page -= 1
            self._refresh_applications()

    def _apps_next_page(self) -> None:
        if self._apps_page < self._max_apps_page():
            self._apps_page += 1
            self._refresh_applications()

    def _max_apps_page(self) -> int:
        return max(1, (self._total_applications + PAGE_SIZE - 1) // PAGE_SIZE)

    _total_applications = 0

    def _refresh_applications(self) -> None:
        previous_id = self._selected_application_id()
        if previous_id is None:
            previous_id = self._selected_id
        status = self._status_filter or None
        stage = self._stage_filter or None
        search = self.search_edit.text().strip() or None
        follow_up_due = self._follow_up_only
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
            total_all = count_applications(conn)
        except Exception as exc:  # noqa: BLE001 - show DB problems inline
            self._application_rows = []
            self._refreshing = True
            try:
                self.apps_table.setRowCount(0)
            finally:
                self._refreshing = False
            self.status_label.setText(f"Could not read applications: {exc}")
            self._show_current_view()
            return

        self._total_applications = total
        self._application_rows = rows
        self._refreshing = True
        try:
            self.apps_table.clearSelection()
            self.apps_table.setUpdatesEnabled(False)
            self.apps_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                self._fill_row(index, row)
            self.apps_table.setUpdatesEnabled(True)
        finally:
            self._refreshing = False

        self._rebuild_kanban()

        all_time = sum(counts.values())
        self.apps_stats_label.setText(
            f"{len(rows)} application(s) shown · all time: {all_time} · "
            f"follow-ups due {due}"
        )
        self.apps_page_label.setText(
            f"Page {self._apps_page} of {max_page} · {total} record(s)"
        )
        self.apps_prev_btn.setEnabled(self._apps_page > 1)
        self.apps_next_btn.setEnabled(self._apps_page < max_page)

        # Empty state content depends on whether any records exist at all.
        if total_all == 0:
            self.empty_state.set_icon("▤")
            self.empty_state.set_title("No applications yet")
            self.empty_state.set_message(
                "Applications appear here after a campaign evaluates jobs or sends emails."
            )
            self.empty_state.set_action(
                "Go to Campaign", lambda: self.navigateRequested.emit("campaign")
            )
        else:
            self.empty_state.set_icon("⌕")
            self.empty_state.set_title("No matching applications")
            self.empty_state.set_message("Try changing the filters or clearing the search.")
            self.empty_state.set_action("Clear filters", self._clear_filters)

        self._show_current_view()

        if not rows:
            self._selected_id = None
            self._clear_details()
            if self.drawer.is_open():
                self.drawer.close_drawer()
            self.status_label.setText(
                f"0 application(s) shown on Tracker (page {self._apps_page} of {max_page})."
            )
            return

        selected_index = -1
        if previous_id is not None:
            for index, row in enumerate(rows):
                if row.get("id") == previous_id:
                    selected_index = index
                    break
        if selected_index >= 0:
            self.apps_table.selectRow(selected_index)
            self._on_selection_changed()
        else:
            self._selected_id = None
            self._clear_details()
            if self.drawer.is_open():
                self.drawer.close_drawer()
        self.status_label.setText(
            f"{len(rows)} application(s) shown on Tracker."
        )

    def _fill_row(self, index: int, row: dict[str, Any]) -> None:
        values = [
            format_timestamp(row.get("applied_at")),
            row.get("company") or "",
            row.get("role") or "",
            row.get("recipient_email") or "",
            "" if row.get("fit_score") is None else str(row.get("fit_score")),
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 4:
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            self.apps_table.setItem(index, column, item)

        status = str(row.get("status") or "")
        status_chip = StatusChip(status=status, parent=self.apps_table)
        if status_chip.text():
            status_chip.setToolTip(status)
        self.apps_table.setCellWidget(index, 5, self._chip_holder(status_chip))

        stage = str(row.get("stage") or "applied")
        stage_chip = StatusChip(status=stage, parent=self.apps_table)
        stage_chip.setToolTip(f"Stage: {_stage_title(stage)}")
        self.apps_table.setCellWidget(index, 6, self._chip_holder(stage_chip))

    def _chip_holder(self, chip: StatusChip) -> QWidget:
        holder = QWidget(self.apps_table)
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(chip)
        return holder

    # -- Kanban -----------------------------------------------------------
    def _rebuild_kanban(self) -> None:
        while True:
            item = self.kanban_layout.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._kanban_columns = {}

        stages = list(PIPELINE_STAGES)
        for row in self._application_rows:
            stage = str(row.get("stage") or "applied")
            if stage not in stages:
                stages.append(stage)
        grouped: dict[str, list[dict[str, Any]]] = {stage: [] for stage in stages}
        for row in self._application_rows:
            grouped[str(row.get("stage") or "applied")].append(row)

        for stage in stages:
            column = QFrame(self.kanban_content)
            column.setProperty("card", True)
            column.setMinimumWidth(220)
            column.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
            column_layout = QVBoxLayout(column)
            column_layout.setContentsMargins(10, 10, 10, 10)
            column_layout.setSpacing(8)
            rows = grouped.get(stage, [])
            header_label = QLabel(f"{_stage_title(stage)} · {len(rows)}", column)
            header_label.setProperty("role", "section")
            column_layout.addWidget(header_label)
            if not rows:
                empty_label = QLabel("No applications", column)
                empty_label.setProperty("role", "meta")
                column_layout.addWidget(empty_label)
            for row in rows:
                subtitle = format_timestamp(row.get("applied_at")) or "—"
                card = _KanbanCard(
                    str(row.get("company") or ""),
                    str(row.get("role") or ""),
                    subtitle,
                    str(row.get("status") or ""),
                    column,
                )
                card.clicked.connect(lambda r=row: self._open_application_row(r))
                column_layout.addWidget(card)
            column_layout.addStretch(1)
            self.kanban_layout.addWidget(column)
            self._kanban_columns[stage] = column
        self.kanban_layout.addStretch(1)

    def _open_application_row(self, row: dict[str, Any]) -> None:
        row_id = row.get("id")
        for index, candidate in enumerate(self._application_rows):
            if candidate.get("id") == row_id:
                self.apps_table.selectRow(index)
                self._on_selection_changed()
                self.drawer.open()
                return

    # -- selection / drawer ----------------------------------------------
    @staticmethod
    def _selected_table_row(table: QTableWidget) -> int:
        rows = {index.row() for index in table.selectedIndexes()}
        return next(iter(rows)) if len(rows) == 1 else -1

    def _selected_application_id(self) -> int | None:
        index = self._selected_table_row(self.apps_table)
        if 0 <= index < len(self._application_rows):
            value = self._application_rows[index].get("id")
            return int(value) if value is not None else None
        return None

    def _selected_application_row(self) -> dict[str, Any] | None:
        index = self._selected_table_row(self.apps_table)
        if 0 <= index < len(self._application_rows):
            return self._application_rows[index]
        return None

    def _on_selection_changed(self) -> None:
        if self._refreshing:
            return
        row = self._selected_application_row()
        if row is None:
            self._selected_id = None
            self._clear_details()
            return
        row_id = row.get("id")
        self._selected_id = int(row_id) if row_id is not None else None
        self._load_details(row)

    def _open_drawer_for_selection(self) -> None:
        row = self._selected_application_row()
        if row is None:
            return
        self._load_details(row)
        self.drawer.open()

    def _clear_details(self) -> None:
        self.drawer_title_label.clear()
        self.drawer_status_chip.set_status("", "neutral")
        self.app_subject.clear()
        self.app_body.clear()
        self.stage_combo.setCurrentIndex(0)
        self.follow_up_enabled.setChecked(False)
        self.follow_up_date.setEnabled(False)
        self.follow_up_date.setDate(QDate.currentDate())
        self.notes_edit.clear()
        self.save_tracking_btn.setEnabled(False)

    def _load_details(self, row: dict[str, Any]) -> None:
        company = str(row.get("company") or "")
        role = str(row.get("role") or "")
        self.drawer_title_label.setText(
            f"{company or 'Application'}" + (f" — {role}" if role else "")
        )
        status = str(row.get("status") or "")
        self.drawer_status_chip.set_status(status=status)
        if not status:
            self.drawer_status_chip.set_status("", "neutral")
        self.app_subject.setText(str(row.get("subject") or ""))
        self.app_body.setPlainText(str(row.get("body") or ""))

        stage = str(row.get("stage") or "applied")
        stage_index = self.stage_combo.findData(stage)
        self.stage_combo.setCurrentIndex(stage_index if stage_index >= 0 else 0)
        follow_up = str(row.get("follow_up_at") or "")
        self.follow_up_enabled.blockSignals(True)
        if follow_up:
            parsed = QDate.fromString(follow_up[:10], "yyyy-MM-dd")
            self.follow_up_enabled.setChecked(True)
            self.follow_up_date.setEnabled(True)
            self.follow_up_date.setDate(parsed if parsed.isValid() else QDate.currentDate())
        else:
            self.follow_up_enabled.setChecked(False)
            self.follow_up_date.setEnabled(False)
            self.follow_up_date.setDate(QDate.currentDate())
        self.follow_up_enabled.blockSignals(False)
        self.notes_edit.setPlainText(str(row.get("notes") or ""))
        self.save_tracking_btn.setEnabled(True)

    # -- tracking / actions ----------------------------------------------
    def _save_tracking(self) -> None:
        row = self._selected_application_row()
        if row is None:
            return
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
        self._selected_id = int(row["id"])
        self.state.notify_data_changed()

    def _mark_selected_sent(self) -> None:
        row = self._selected_application_row()
        if row is None:
            return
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
        self._selected_id = int(row["id"])
        self._refresh_applications()
        self.state.notify_data_changed()

    def _suppress_selected(self) -> None:
        row = self._selected_application_row()
        if row is None:
            return
        email = str(row.get("recipient_email") or "")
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
            add_suppressed(self.context.applications(), email, "Suppressed from tracker")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Suppress recipient", str(exc))
            return
        self.status_label.setText(f"Suppressed {email}.")
        self.state.notify_data_changed()

    def _delete_selected_application(self) -> None:
        row = self._selected_application_row()
        if row is None:
            return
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
        self._selected_id = None
        if self.drawer.is_open():
            self.drawer.close_drawer()
        self._refresh_applications()
        self.state.notify_data_changed()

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
        self._selected_id = None
        self._refresh_applications()
        self.state.notify_data_changed()

    # -- replies ----------------------------------------------------------
    def _check_replies(self) -> None:
        address = (os.environ.get("GMAIL_ADDRESS") or "").strip()
        password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        if not address or not password:
            QMessageBox.information(
                self,
                "Check replies",
                "Reply detection reads the Inbox over IMAP, which needs a Gmail "
                "address and App Password. Open Settings → Accounts, choose "
                "\"App password\", enter your address and App Password, then save. "
                "(The Gmail API OAuth token cannot be used for IMAP.)",
            )
            return
        self.check_replies_btn.setEnabled(False)
        self.status_label.setText("Checking the Gmail Inbox for replies…")
        worker = TaskWorker(scan_replies, self.context.settings.db_path, address, password)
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
        self._refresh_applications()
        self.state.notify_data_changed()

    def _on_replies_error(self, message: str) -> None:
        self.status_label.setText("Reply check failed.")
        QMessageBox.critical(self, "Check replies", message)

    # -- export -----------------------------------------------------------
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


__all__ = [
    "APPLICATION_EXPORT_FIELDS",
    "PAGE_SIZE",
    "STATUS_FILTERS",
    "TrackerPage",
]
