"""History tab: browse logged applications and past batch runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import database, theme
from app.context import AppContext
from src.db import list_applications

STATUS_COLORS = {
    "sent": theme.SUCCESS,
    "dry_run": theme.ACCENT,
    "skipped": theme.TEXT_MUTED,
    "error": theme.DANGER,
    "quit": theme.WARNING,
    "completed": theme.SUCCESS,
    "cancelled": theme.WARNING,
    "failed": theme.DANGER,
    "running": theme.ACCENT,
}


def format_timestamp(value: Optional[str]) -> str:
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
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def set_row(table: QTableWidget, row: int, values: list[Any], status: str = "") -> None:
    for column, value in enumerate(values):
        item = QTableWidgetItem("" if value is None else str(value))
        if column == 0 and status in STATUS_COLORS:
            item.setForeground(QColor(STATUS_COLORS[status]))
        table.setItem(row, column, item)


class HistoryTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._application_rows: list[dict[str, Any]] = []
        self._run_rows: list[dict[str, Any]] = []
        self._run_item_rows: list[dict[str, Any]] = []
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
        layout.addWidget(self.inner)

        self.status_label = QLabel("")
        self.status_label.setProperty("muted", True)
        layout.addWidget(self.status_label)

    def _build_applications_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)

        toolbar = QHBoxLayout()
        self.status_filter = QComboBox()
        self.status_filter.addItem("All statuses", "")
        for status in ("sent", "dry_run", "skipped"):
            self.status_filter.addItem(status, status)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search company, role, recipient or subject…")
        self.refresh_apps_btn = QPushButton("Refresh")
        toolbar.addWidget(self.status_filter)
        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.refresh_apps_btn)
        layout.addLayout(toolbar)

        splitter = QSplitter()
        self.apps_table = make_table(["Date", "Company", "Role", "Recipient", "Score", "Status"])
        splitter.addWidget(self.apps_table)

        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(QLabel("Subject"))
        self.app_subject = QLineEdit()
        self.app_subject.setReadOnly(True)
        details_layout.addWidget(self.app_subject)
        details_layout.addWidget(QLabel("Body"))
        self.app_body = QPlainTextEdit()
        self.app_body.setReadOnly(True)
        details_layout.addWidget(self.app_body)
        splitter.addWidget(details)
        splitter.setSizes([600, 350])
        layout.addWidget(splitter, 1)
        return page

    def _build_runs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)

        toolbar = QHBoxLayout()
        self.refresh_runs_btn = QPushButton("Refresh")
        toolbar.addStretch(1)
        toolbar.addWidget(self.refresh_runs_btn)
        layout.addLayout(toolbar)

        splitter = QSplitter()
        self.runs_table = make_table(
            ["Started", "Mode", "Min score", "Model", "Evaluated", "Sent", "Dry-run", "Skipped", "Status"]
        )
        splitter.addWidget(self.runs_table)

        items_widget = QWidget()
        items_layout = QVBoxLayout(items_widget)
        items_layout.setContentsMargins(0, 0, 0, 0)
        self.run_items_table = make_table(["Company", "Role", "Recipient", "Score", "Status"])
        items_layout.addWidget(self.run_items_table, 1)
        items_layout.addWidget(QLabel("Selected item"))
        self.run_item_details = QPlainTextEdit()
        self.run_item_details.setReadOnly(True)
        self.run_item_details.setPlaceholderText("Select a run item to inspect its draft or error.")
        items_layout.addWidget(self.run_item_details)
        splitter.addWidget(items_widget)
        splitter.setOrientation(Qt.Orientation.Vertical)
        splitter.setSizes([350, 400])
        layout.addWidget(splitter, 1)
        return page

    def _connect(self) -> None:
        self.refresh_apps_btn.clicked.connect(self._refresh_applications)
        self.refresh_runs_btn.clicked.connect(self._refresh_runs)
        self.status_filter.currentIndexChanged.connect(self._refresh_applications)
        self.search_edit.textChanged.connect(self._refresh_applications)
        self.apps_table.itemSelectionChanged.connect(self._show_application_details)
        self.runs_table.itemSelectionChanged.connect(self._load_run_items)
        self.run_items_table.itemSelectionChanged.connect(self._show_run_item_details)
        self.context.runFinished.connect(self.refresh)
        self.context.settingChanged.connect(self._on_setting_changed)

    def _on_setting_changed(self, name: str) -> None:
        if name == "db_path":
            self.refresh()

    # -- refresh ----------------------------------------------------------
    def refresh(self) -> None:
        self._refresh_applications()
        self._refresh_runs()

    def _refresh_applications(self) -> None:
        status = self.status_filter.currentData() or None
        search = self.search_edit.text().strip() or None
        try:
            rows = list_applications(self.context.applications(), status=status, search=search)
        except Exception as exc:  # noqa: BLE001 - show DB problems inline
            self._application_rows = []
            self.apps_table.setRowCount(0)
            self.status_label.setText(f"Could not read applications: {exc}")
            return
        self._application_rows = rows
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
                ],
                status=str(row.get("status", "")),
            )
        self.app_subject.clear()
        self.app_body.clear()
        self.status_label.setText(f"{len(rows)} application(s) shown.")

    def _refresh_runs(self) -> None:
        try:
            rows = database.list_runs(self.context.history)
        except Exception as exc:  # noqa: BLE001
            self._run_rows = []
            self.runs_table.setRowCount(0)
            self.status_label.setText(f"Could not read runs: {exc}")
            return
        self._run_rows = rows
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
        self.run_items_table.setRowCount(0)
        self.run_item_details.clear()

    # -- details ----------------------------------------------------------
    def _selected_row(self, table: QTableWidget) -> int:
        rows = {index.row() for index in table.selectedIndexes()}
        return next(iter(rows)) if len(rows) == 1 else -1

    def _show_application_details(self) -> None:
        index = self._selected_row(self.apps_table)
        if index < 0 or index >= len(self._application_rows):
            return
        row = self._application_rows[index]
        self.app_subject.setText(str(row.get("subject") or ""))
        self.app_body.setPlainText(str(row.get("body") or ""))

    def _load_run_items(self) -> None:
        index = self._selected_row(self.runs_table)
        if index < 0 or index >= len(self._run_rows):
            return
        run_id = int(self._run_rows[index]["id"])
        items = database.get_run_items(self.context.history, run_id)
        self._run_item_rows = items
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
        self.run_item_details.clear()

    def _show_run_item_details(self) -> None:
        index = self._selected_row(self.run_items_table)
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
