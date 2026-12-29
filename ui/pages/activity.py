"""Activity page: upcoming scheduled runs and expandable past runs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import database
from ui.app_state import AppState
from ui.utils import format_timestamp
from ui.widgets import make_button
from ui.widgets.card import Card
from ui.widgets.empty_state import EmptyState
from ui.widgets.status_chip import StatusChip, humanize_status

PAGE_SIZE = 100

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

RUN_STATUS_FILTERS = [
    ("All statuses", ""),
    ("Completed", "completed"),
    ("Cancelled", "cancelled"),
    ("Failed", "failed"),
    ("Running", "running"),
]

_RUN_LOADED_ROLE = Qt.ItemDataRole.UserRole + 1


class ActivityPage(QWidget):
    """Scheduled runs pinned on top, plus past runs with expandable items."""

    navigateRequested = Signal(str)
    reuseRequested = Signal(object)

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self._scheduled_rows: list[dict[str, Any]] = []
        self._run_rows: list[dict[str, Any]] = []
        self._run_item_rows: list[dict[str, Any]] = []
        self._items_for_run: dict[int, list[dict[str, Any]]] = {}
        self._runs_page = 1
        self._total_runs = 0
        self._build_ui()
        self._connect()
        self.refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel("Activity", self)
        title.setProperty("role", "title")
        layout.addWidget(title)
        subtitle = QLabel(
            "Scheduled runs appear at the top. Open a past run to inspect its drafts and errors.",
            self,
        )
        subtitle.setProperty("role", "meta")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # -- Upcoming runs card ---------------------------------------------
        self.scheduled_card = Card("Upcoming runs", self)
        self.cancel_schedule_btn = make_button(
            "Cancel selected", "danger", tooltip="Cancel the selected scheduled run"
        )
        self.refresh_schedules_btn = make_button(
            "Refresh", "ghost", tooltip="Reload scheduled runs"
        )
        self.scheduled_card.add_action(self.cancel_schedule_btn)
        self.scheduled_card.add_action(self.refresh_schedules_btn)
        self.scheduled_note = QLabel(
            "Scheduled runs start automatically while the app is open.", self.scheduled_card.body
        )
        self.scheduled_note.setProperty("role", "meta")
        self.scheduled_note.setWordWrap(True)
        self.scheduled_card.add_widget(self.scheduled_note)

        self.scheduled_table = QTableWidget(0, 5, self.scheduled_card.body)
        self.scheduled_table.setHorizontalHeaderLabels(
            ["When", "Mode", "Status", "Created", "Actions"]
        )
        self.scheduled_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scheduled_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.scheduled_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.scheduled_table.setAlternatingRowColors(True)
        self.scheduled_table.setShowGrid(False)
        self.scheduled_table.verticalHeader().setVisible(False)
        self.scheduled_table.verticalHeader().setDefaultSectionSize(36)
        self.scheduled_table.setAccessibleName("Scheduled runs table")
        sched_header = self.scheduled_table.horizontalHeader()
        sched_header.setHighlightSections(False)
        sched_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        sched_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sched_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        sched_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        sched_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.scheduled_table.setMaximumHeight(190)

        self.scheduled_page = QWidget(self.scheduled_card.body)
        scheduled_page_layout = QVBoxLayout(self.scheduled_page)
        scheduled_page_layout.setContentsMargins(0, 0, 0, 0)
        scheduled_page_layout.addWidget(self.scheduled_table)

        self.scheduled_empty = EmptyState(
            "No scheduled runs",
            "Schedule a campaign from the Campaign page and it will appear here.",
            icon="◷",
            action_text="Go to Campaign",
            on_action=lambda: self.navigateRequested.emit("campaign"),
            parent=self.scheduled_card.body,
            action_variant="secondary",
        )
        self.scheduled_stack = QStackedWidget(self.scheduled_card.body)
        self.scheduled_stack.addWidget(self.scheduled_page)
        self.scheduled_stack.addWidget(self.scheduled_empty)
        self.scheduled_card.add_widget(self.scheduled_stack)
        layout.addWidget(self.scheduled_card)

        # -- Past runs card --------------------------------------------------
        self.runs_card = Card("Past runs", self)
        self.run_status_filter = QComboBox(self.runs_card.body)
        for label, value in RUN_STATUS_FILTERS:
            self.run_status_filter.addItem(label, value)
        self.run_status_filter.setAccessibleName("Filter runs by status")
        self.runs_stats_label = QLabel("", self.runs_card.body)
        self.runs_stats_label.setProperty("role", "meta")
        self.reuse_run_btn = make_button(
            "Reuse settings",
            tooltip="Load this run's resume, CSV, model and score into Campaign",
        )
        self.reuse_run_btn.setEnabled(False)
        self.export_run_items_btn = make_button(
            "Export items", tooltip="Export the selected run's items to a CSV file"
        )
        self.refresh_runs_btn = make_button(
            "Refresh", "ghost", tooltip="Reload past runs"
        )

        runs_toolbar = QHBoxLayout()
        runs_toolbar.setContentsMargins(0, 0, 0, 0)
        runs_toolbar.setSpacing(8)
        runs_toolbar.addWidget(self.run_status_filter)
        runs_toolbar.addWidget(self.runs_stats_label, 1)
        runs_toolbar.addWidget(self.reuse_run_btn)
        runs_toolbar.addWidget(self.export_run_items_btn)
        runs_toolbar.addWidget(self.refresh_runs_btn)
        self.runs_card.add_layout(runs_toolbar)

        runs_pager = QHBoxLayout()
        runs_pager.setContentsMargins(0, 0, 0, 0)
        runs_pager.setSpacing(8)
        self.runs_prev_btn = make_button("‹ Prev", "ghost", tooltip="Previous page")
        self.runs_next_btn = make_button("Next ›", "ghost", tooltip="Next page")
        self.runs_page_label = QLabel("", self.runs_card.body)
        self.runs_page_label.setProperty("role", "meta")
        runs_pager.addWidget(self.runs_prev_btn)
        runs_pager.addWidget(self.runs_next_btn)
        runs_pager.addStretch(1)
        runs_pager.addWidget(self.runs_page_label)
        self.runs_card.add_layout(runs_pager)

        splitter = QSplitter(Qt.Orientation.Vertical, self.runs_card.body)
        splitter.setChildrenCollapsible(False)

        self.runs_tree = QTreeWidget(splitter)
        self.runs_tree.setHeaderLabels(
            ["Run", "Started", "Mode", "Results", "Status"]
        )
        self.runs_tree.setRootIsDecorated(True)
        self.runs_tree.setAlternatingRowColors(True)
        self.runs_tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.runs_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.runs_tree.setUniformRowHeights(True)
        self.runs_tree.setAccessibleName("Past runs list")
        tree_header = self.runs_tree.header()
        tree_header.setStretchLastSection(False)
        tree_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tree_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tree_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        tree_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tree_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        splitter.addWidget(self.runs_tree)

        detail_frame = QFrame(splitter)
        detail_frame.setProperty("card", True)
        detail_layout = QVBoxLayout(detail_frame)
        detail_layout.setContentsMargins(12, 10, 12, 12)
        detail_layout.setSpacing(6)
        item_header = QHBoxLayout()
        item_header.setContentsMargins(0, 0, 0, 0)
        item_header.setSpacing(8)
        item_caption = QLabel("Selected item", detail_frame)
        item_caption.setProperty("role", "section")
        item_header.addWidget(item_caption, 1)
        self.copy_item_btn = make_button(
            "Copy", "ghost", tooltip="Copy the selected item contents"
        )
        item_header.addWidget(self.copy_item_btn)
        detail_layout.addLayout(item_header)
        self.run_item_details = QPlainTextEdit(detail_frame)
        self.run_item_details.setReadOnly(True)
        self.run_item_details.setPlaceholderText(
            "Select a run item to inspect its draft or error."
        )
        self.run_item_details.setAccessibleName("Run item details")
        detail_layout.addWidget(self.run_item_details, 1)
        splitter.addWidget(detail_frame)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([260, 200])

        runs_page = QWidget(self.runs_card.body)
        runs_page_layout = QVBoxLayout(runs_page)
        runs_page_layout.setContentsMargins(0, 0, 0, 0)
        runs_page_layout.addWidget(splitter)

        self.runs_empty = EmptyState(
            "No runs yet",
            "Start a campaign to record your first run here.",
            icon="▷",
            action_text="Go to Campaign",
            on_action=lambda: self.navigateRequested.emit("campaign"),
            parent=self.runs_card.body,
        )
        self.runs_stack = QStackedWidget(self.runs_card.body)
        self.runs_stack.addWidget(runs_page)
        self.runs_stack.addWidget(self.runs_empty)
        self.runs_card.add_widget(self.runs_stack, 1)
        layout.addWidget(self.runs_card, 1)

        self.status_label = QLabel("", self)
        self.status_label.setProperty("role", "meta")
        layout.addWidget(self.status_label)

        # Backwards-friendly alias for code/tests that still say runs_table.
        self.runs_table = self.runs_tree

    def _connect(self) -> None:
        self.refresh_schedules_btn.clicked.connect(self._refresh_scheduled)
        self.cancel_schedule_btn.clicked.connect(self._cancel_schedule)
        self.refresh_runs_btn.clicked.connect(self._refresh_runs)
        self.run_status_filter.currentIndexChanged.connect(self._reset_runs_page)
        self.runs_prev_btn.clicked.connect(self._runs_previous_page)
        self.runs_next_btn.clicked.connect(self._runs_next_page)
        self.reuse_run_btn.clicked.connect(self._reuse_run_settings)
        self.export_run_items_btn.clicked.connect(self._export_run_items)
        self.runs_tree.currentItemChanged.connect(self._on_current_item_changed)
        self.runs_tree.itemExpanded.connect(self._on_item_expanded)
        self.copy_item_btn.clicked.connect(self._copy_details)
        self.state.dataChanged.connect(self.refresh)
        self.state.settingChanged.connect(self._on_setting_changed)

    def _on_setting_changed(self, name: str) -> None:
        if name in {"db_path"}:
            self.refresh()

    def _copy_details(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.run_item_details.toPlainText())

    # -- scheduled runs ---------------------------------------------------
    def refresh(self) -> None:
        self._refresh_scheduled()
        self._refresh_runs()

    def refresh_schedules(self) -> None:
        self._refresh_scheduled()

    @staticmethod
    def _selected_table_row(table: QTableWidget) -> int:
        rows = {index.row() for index in table.selectedIndexes()}
        return next(iter(rows)) if len(rows) == 1 else -1

    @staticmethod
    def _chip_cell(status: str, parent: QWidget) -> QWidget:
        """Wrap a :class:`StatusChip` for placement in a table/tree cell."""
        holder = QWidget(parent)
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(0)
        layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        chip = StatusChip(status=status, parent=holder)
        chip.setAccessibleName(f"Status: {humanize_status(status)}")
        layout.addWidget(chip)
        return holder

    def _refresh_scheduled(self) -> None:
        try:
            rows = database.list_scheduled_runs(self.context.history)
        except Exception as exc:  # noqa: BLE001
            self._scheduled_rows = []
            self.scheduled_table.setRowCount(0)
            self.status_label.setText(f"Could not read scheduled runs: {exc}")
            self.scheduled_stack.setCurrentWidget(self.scheduled_empty)
            return

        rows.sort(
            key=lambda row: (
                0 if row.get("status") == "pending" else 1,
                str(row.get("run_at") or ""),
            )
        )
        self._scheduled_rows = rows
        table = self.scheduled_table
        table.setUpdatesEnabled(False)
        try:
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                try:
                    options = json.loads(row.get("options_json") or "{}")
                except (TypeError, ValueError):
                    options = {}
                send = bool(options.get("send")) if isinstance(options, dict) else False
                status = str(row.get("status") or "")
                values = {
                    0: format_timestamp(row.get("run_at")),
                    1: "Send" if send else "Dry-run",
                    3: format_timestamp(row.get("created_at")),
                }
                for column, value in values.items():
                    table.setItem(index, column, QTableWidgetItem(value))
                table.setCellWidget(index, 2, self._chip_cell(status, table))
                if status == "pending":
                    cancel = make_button(
                        "Cancel",
                        "danger",
                        tooltip="Cancel this scheduled run",
                        accessible_name=f"Cancel scheduled run for {format_timestamp(row.get('run_at'))}",
                    )
                    cancel.clicked.connect(
                        lambda _checked=False, rid=int(row["id"]): self._cancel_schedule_by_id(rid)
                    )
                    holder = QWidget(table)
                    holder_layout = QHBoxLayout(holder)
                    holder_layout.setContentsMargins(6, 2, 6, 2)
                    holder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    holder_layout.addWidget(cancel)
                    table.setCellWidget(index, 4, holder)
                else:
                    table.setItem(index, 4, QTableWidgetItem(""))
        finally:
            table.setUpdatesEnabled(True)

        if rows:
            self.scheduled_stack.setCurrentWidget(self.scheduled_page)
        else:
            self.scheduled_stack.setCurrentWidget(self.scheduled_empty)
        any_pending = any(row.get("status") == "pending" for row in rows)
        self.cancel_schedule_btn.setEnabled(any_pending)

    def _cancel_schedule_by_id(self, schedule_id: int) -> None:
        for row in self._scheduled_rows:
            if int(row.get("id", -1)) == int(schedule_id):
                self._cancel_schedule_row(row)
                return

    def _cancel_schedule_row(self, row: dict[str, Any]) -> None:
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
        self.state.notify_data_changed()

    def _cancel_schedule(self) -> None:
        index = self._selected_table_row(self.scheduled_table)
        if index < 0 or index >= len(self._scheduled_rows):
            QMessageBox.information(self, "Schedule", "Select a scheduled run first.")
            return
        self._cancel_schedule_row(self._scheduled_rows[index])

    # -- past runs --------------------------------------------------------
    def _reset_runs_page(self) -> None:
        self._runs_page = 1
        self._refresh_runs()

    def _runs_previous_page(self) -> None:
        if self._runs_page > 1:
            self._runs_page -= 1
            self._refresh_runs()

    def _runs_next_page(self) -> None:
        max_page = max(1, (self._total_runs + PAGE_SIZE - 1) // PAGE_SIZE)
        if self._runs_page < max_page:
            self._runs_page += 1
            self._refresh_runs()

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
            total_all = database.count_runs(self.context.history)
        except Exception as exc:  # noqa: BLE001
            self._run_rows = []
            self.runs_tree.clear()
            self.runs_stack.setCurrentWidget(self.runs_empty)
            self.status_label.setText(f"Could not read runs: {exc}")
            return

        self._total_runs = total
        self._run_rows = rows
        self._items_for_run.clear()
        self._run_item_rows = []
        self.runs_tree.blockSignals(True)
        self.runs_tree.clear()
        self._runs_by_tree_item: dict[int, QTreeWidgetItem] = {}
        for row in rows:
            run_id = int(row["id"])
            tree_item = QTreeWidgetItem(
                [
                    f"#{run_id}",
                    format_timestamp(row.get("started_at")),
                    str(row.get("mode") or ""),
                    (
                        f"{row.get('evaluated', 0)} evaluated · {row.get('sent', 0)} sent · "
                        f"{row.get('dry_run', 0)} dry-run · {row.get('skipped', 0)} skipped"
                    ),
                    "",
                ]
            )
            status = str(row.get("status") or "")
            tree_item.setData(0, Qt.ItemDataRole.UserRole, {"kind": "run", "run": row})
            tree_item.setToolTip(
                0,
                f"Run #{run_id} — {row.get('model') or ''}\n"
                f"Resume: {row.get('resume_path') or ''}\n"
                f"Jobs CSV: {row.get('csv_path') or ''}",
            )
            self.runs_tree.addTopLevelItem(tree_item)
            tree_item.setSizeHint(4, QSize(0, 30))
            self.runs_tree.setItemWidget(
                tree_item, 4, self._chip_cell(status, self.runs_tree)
            )
            self._runs_by_tree_item[run_id] = tree_item
        self.runs_tree.blockSignals(False)

        if rows:
            self.runs_stack.setCurrentIndex(0)
        else:
            self.runs_stack.setCurrentWidget(self.runs_empty)
            if total_all == 0:
                self.runs_empty.set_icon("▷")
                self.runs_empty.set_title("No runs yet")
                self.runs_empty.set_message(
                    "Start a campaign to record your first run here."
                )
                self.runs_empty.set_action(
                    "Go to Campaign", lambda: self.navigateRequested.emit("campaign")
                )
            else:
                self.runs_empty.set_icon("⌕")
                self.runs_empty.set_title("No runs match this filter")
                self.runs_empty.set_message("Try a different run status filter.")
                self.runs_empty.set_action("Clear filter", self._clear_run_filter)

        self.runs_stats_label.setText(
            f"Showing {len(rows)} of {total} run(s)" if total else "Showing 0 runs"
        )
        self.runs_page_label.setText(
            f"Page {self._runs_page} of {max_page} · {total} run(s)"
        )
        self.runs_prev_btn.setEnabled(self._runs_page > 1)
        self.runs_next_btn.setEnabled(self._runs_page < max_page)
        self.run_item_details.clear()
        self.reuse_run_btn.setEnabled(False)

        if previous_id is not None and previous_id in self._runs_by_tree_item:
            tree_item = self._runs_by_tree_item[previous_id]
            self.runs_tree.setCurrentItem(tree_item)

    def _clear_run_filter(self) -> None:
        self.run_status_filter.setCurrentIndex(0)
        self._runs_page = 1
        self._refresh_runs()

    def _load_run_children(self, run_item: QTreeWidgetItem) -> list[dict[str, Any]]:
        data = run_item.data(0, Qt.ItemDataRole.UserRole) or {}
        run = data.get("run") or {}
        run_id = int(run.get("id", 0))
        if run_item.data(0, _RUN_LOADED_ROLE):
            return self._items_for_run.get(run_id, [])
        try:
            items = database.get_run_items(self.context.history, run_id)
        except Exception:
            items = []
        self._items_for_run[run_id] = items
        run_item.setData(0, _RUN_LOADED_ROLE, True)
        for item in items:
            child = QTreeWidgetItem(
                [
                    str(item.get("company") or ""),
                    str(item.get("role") or ""),
                    "" if item.get("fit_score") is None else str(item.get("fit_score")),
                    "",
                    str(item.get("recipient_email") or ""),
                ]
            )
            child.setData(
                0,
                Qt.ItemDataRole.UserRole,
                {"kind": "item", "item": item, "run": run},
            )
            status = str(item.get("status") or "")
            if item.get("error"):
                child.setToolTip(0, str(item.get("error")))
            run_item.addChild(child)
            child.setSizeHint(3, QSize(0, 28))
            self.runs_tree.setItemWidget(
                child, 3, self._chip_cell(status, self.runs_tree)
            )
        return items

    def _on_item_expanded(self, item: QTreeWidgetItem) -> None:
        if item.parent() is None:
            self._load_run_children(item)

    @staticmethod
    def _item_payload(item: QTreeWidgetItem | None) -> dict[str, Any]:
        if item is None:
            return {}
        data = item.data(0, Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else {}

    def _selected_run_id(self) -> int | None:
        item = self.runs_tree.currentItem()
        if item is None:
            return None
        payload = self._item_payload(item)
        run = payload.get("run") or {}
        raw_id = run.get("id")
        if payload.get("kind") == "run":
            return int(raw_id) if raw_id is not None else None
        parent = item.parent()
        if parent is not None:
            parent_payload = self._item_payload(parent)
            parent_run = parent_payload.get("run") or {}
            parent_id = parent_run.get("id")
            if parent_id is not None:
                return int(parent_id)
        return int(raw_id) if raw_id is not None else None

    def _selected_run_item(self) -> dict[str, Any] | None:
        item = self.runs_tree.currentItem()
        if item is None:
            return None
        payload = self._item_payload(item)
        if payload.get("kind") == "item":
            item_row = payload.get("item")
            return item_row if isinstance(item_row, dict) else None
        return None

    def _on_current_item_changed(
        self, current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        if current is None:
            self.reuse_run_btn.setEnabled(False)
            return
        payload = self._item_payload(current)
        if payload.get("kind") == "item":
            run = payload.get("run") or {}
            run_id = int(run.get("id", 0))
            parent = current.parent()
            if parent is not None:
                items = self._load_run_children(parent)
                self._run_item_rows = items
            self.reuse_run_btn.setEnabled(run_id > 0)
            item_row = payload.get("item")
            if isinstance(item_row, dict):
                self._show_run_item_details(item_row)
            return
        run = payload.get("run") or {}
        run_id = int(run.get("id", 0))
        if current.data(0, _RUN_LOADED_ROLE) or current.childCount() == 0:
            items = self._load_run_children(current)
        else:
            items = self._load_run_children(current)
        self._run_item_rows = items
        self.reuse_run_btn.setEnabled(run_id > 0)
        self._show_run_summary(run)

    def _show_run_summary(self, run: dict[str, Any]) -> None:
        lines = [
            f"Run #{run.get('id')}",
            f"Started: {format_timestamp(run.get('started_at'))}",
            f"Mode: {run.get('mode') or ''}",
            f"Model: {run.get('model') or ''}",
            f"Minimum fit score: {run.get('min_score') if run.get('min_score') is not None else ''}",
            f"Resume: {run.get('resume_path') or ''}",
            f"Jobs CSV: {run.get('csv_path') or ''}",
            (
                f"Results: {run.get('evaluated', 0)} evaluated · {run.get('sent', 0)} sent · "
                f"{run.get('dry_run', 0)} dry-run · {run.get('skipped', 0)} skipped"
            ),
            f"Status: {run.get('status') or ''}",
        ]
        if run.get("error"):
            lines += ["", f"Error: {run['error']}"]
        lines += ["", "Expand the run and select an item to inspect its draft or error."]
        self.run_item_details.setPlainText("\n".join(lines))

    def _show_run_item_details(self, item: dict[str, Any]) -> None:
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

    # -- actions ----------------------------------------------------------
    def _reuse_run_settings(self) -> None:
        run_id = self._selected_run_id()
        if run_id is None:
            QMessageBox.information(self, "Reuse settings", "Select a run first.")
            return
        run = database.get_run(self.context.history, int(run_id))
        if run is None:
            return
        self.reuseRequested.emit(run)
        self.status_label.setText(f"Loaded settings from run #{run.get('id')} into Campaign.")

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


__all__ = [
    "ActivityPage",
    "PAGE_SIZE",
    "RUN_ITEM_EXPORT_FIELDS",
    "RUN_STATUS_FILTERS",
]
