"""Jobs page: import, search, edit (drawer) and export the jobs CSV queue."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from src.batch import load_jobs, save_jobs
from ui.app_state import AppState
from ui.widgets import make_button
from ui.widgets.drawer import Drawer
from ui.widgets.empty_state import EmptyState
from ui.widgets.path_field import PathField
from ui.widgets.status_chip import StatusChip

COLUMNS = ["Company", "Role", "HR email", "Description"]
KEYS = ["company", "role", "hr_email", "job_description"]
DESCRIPTION_COLUMN = 3


class JobsPage(QWidget):
    """Manage the outreach queue; only place the jobs CSV is chosen."""

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self.setAcceptDrops(True)

        self._editor_row: int | None = None
        self._editor_is_new = False
        self._dirty = False
        self._loading_editor = False
        self._syncing_csv_path = False

        self._build_ui()
        self._build_drawer()
        self._connect()
        self._refresh_path()
        self._autoload_configured_csv()
        self._update_badge()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel("Jobs", self)
        title.setProperty("role", "title")
        layout.addWidget(title)

        subtitle = QLabel(
            "Import a CSV of companies and roles, review the list, then export your changes back to the same file.",
            self,
        )
        subtitle.setProperty("role", "meta")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(8)
        csv_label = QLabel("Jobs CSV", self)
        csv_label.setProperty("fieldLabel", True)
        path_row.addWidget(csv_label)
        self.path_field = PathField("", self, change_text="", read_only=True)
        self.path_field.setAccessibleName("Jobs CSV file")
        path_row.addWidget(self.path_field, 1)
        layout.addLayout(path_row)

        # -- toolbar --------------------------------------------------------
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search company, role, HR email or description…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setAccessibleName("Search jobs")
        self.search_edit.setToolTip("Filter the table without changing the CSV")
        toolbar.addWidget(self.search_edit, 1)

        self.import_btn = make_button(
            "Import CSV",
            tooltip="Choose a jobs CSV file and load it into the table (Ctrl+O)",
        )
        self.export_btn = make_button(
            "Export CSV",
            "ghost",
            tooltip="Validate and save the table back to the jobs CSV (Ctrl+S)",
        )
        self.add_btn = make_button(
            "Add job",
            "primary",
            tooltip="Add a new row and edit it in the side panel",
        )
        self.count_badge = StatusChip("0 jobs", neutral=True, parent=self)
        self.count_badge.setAccessibleName("Job count")
        toolbar.addWidget(self.import_btn)
        toolbar.addWidget(self.export_btn)
        toolbar.addWidget(self.add_btn)
        toolbar.addSpacing(4)
        toolbar.addWidget(self.count_badge)
        layout.addLayout(toolbar)

        # -- table + empty state --------------------------------------------
        self.model = QStandardItemModel(0, len(COLUMNS), self)
        self.model.setHorizontalHeaderLabels(COLUMNS)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)

        self.table = QTableView(self)
        self.table.setModel(self.proxy)
        self.table.setToolTip("Click a row to edit it in the side panel")
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setHighlightSections(False)
        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 210)
        self.table.setAccessibleName("Jobs table")

        table_page = QWidget(self)
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.table)

        self.empty_state = EmptyState(parent=self)
        self.table_stack = QStackedWidget(self)
        self.table_stack.addWidget(table_page)
        self.table_stack.addWidget(self.empty_state)
        layout.addWidget(self.table_stack, 1)

        self.status_label = QLabel("No jobs loaded.", self)
        self.status_label.setProperty("role", "meta")
        layout.addWidget(self.status_label)

        # Compatibility helper for callers/tests that remove selected rows
        # directly instead of going through the editor drawer. Not part of the
        # visible layout (removal lives in the drawer and via the Delete key).
        self.remove_btn = make_button(
            "Delete selected", "danger", tooltip="Remove the selected job rows"
        )
        self.remove_btn.setParent(self)
        self.remove_btn.setVisible(False)
        self.remove_btn.clicked.connect(self._remove_selected)

        delete_shortcut = QShortcut(QKeySequence.StandardKey.Delete, self.table)
        delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_shortcut.activated.connect(self._remove_selected)

        self._update_empty_state()

    def _build_drawer(self) -> None:
        self.drawer = Drawer(self, "Edit job", width=430)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.addStretch(1)
        self.unsaved_label = QLabel("● Unsaved changes", self.drawer)
        self.unsaved_label.setProperty("unsaved", True)
        self.unsaved_label.setVisible(False)
        header_row.addWidget(self.unsaved_label)
        self.drawer.add_layout(header_row)

        self.company_edit = QLineEdit(self.drawer)
        self.company_edit.setPlaceholderText("Acme Corp")
        self.role_edit = QLineEdit(self.drawer)
        self.role_edit.setPlaceholderText("Backend Engineer")
        self.hr_email_edit = QLineEdit(self.drawer)
        self.hr_email_edit.setPlaceholderText("hr@company.com")
        self.description_edit = QPlainTextEdit(self.drawer)
        self.description_edit.setPlaceholderText(
            "Paste the job description here. It is used to tailor the email."
        )
        self.description_edit.setMinimumHeight(190)

        self.drawer.add_widget(self._field("Company", self.company_edit, "Company name"))
        self.drawer.add_widget(self._field("Role", self.role_edit, "Job title"))
        self.drawer.add_widget(self._field("HR email", self.hr_email_edit, "Recipient email"))
        self.drawer.add_widget(
            self._field("Description", self.description_edit, "Job description")
        )
        self.drawer.add_stretch(1)

        self.delete_job_btn = make_button(
            "Delete", "danger", tooltip="Remove this job from the table"
        )
        self.drawer_duplicate_btn = make_button(
            "Duplicate", "ghost", tooltip="Append a copy of this job"
        )
        self.save_job_btn = make_button(
            "Save", "primary", tooltip="Apply these changes to the job row"
        )
        self.save_job_btn.setEnabled(False)
        self.drawer.add_footer_widget(self.delete_job_btn)
        self.drawer.add_footer_stretch()
        self.drawer.add_footer_widget(self.drawer_duplicate_btn)
        self.drawer.add_footer_widget(self.save_job_btn)

    def _field(self, label: str, widget: QWidget, accessible_name: str) -> QWidget:
        container = QWidget(self.drawer)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        caption = QLabel(label, container)
        caption.setProperty("fieldLabel", True)
        layout.addWidget(caption)
        widget.setAccessibleName(accessible_name)
        layout.addWidget(widget)
        return container

    def _connect(self) -> None:
        self.import_btn.clicked.connect(self.import_csv)
        self.export_btn.clicked.connect(self.export_csv)
        self.add_btn.clicked.connect(self._add_job)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.table.clicked.connect(self._on_table_clicked)
        self.table.activated.connect(self._on_table_clicked)
        self.drawer.closed.connect(self._on_drawer_closed)
        self.save_job_btn.clicked.connect(self._save_editor)
        self.delete_job_btn.clicked.connect(self._delete_editor_row)
        self.drawer_duplicate_btn.clicked.connect(self._duplicate_editor_row)
        for edit in (self.company_edit, self.role_edit, self.hr_email_edit):
            edit.textChanged.connect(self._on_editor_changed)
        self.description_edit.textChanged.connect(self._on_editor_changed)
        self.state.settingChanged.connect(self._on_setting_changed)

    # -- settings / path --------------------------------------------------
    def _refresh_path(self) -> None:
        self.path_field.set_path(self.context.settings.csv_path)

    def _on_setting_changed(self, name: str) -> None:
        if name == "csv_path":
            self._refresh_path()
            if not self._syncing_csv_path:
                self._autoload_configured_csv()

    def _autoload_configured_csv(self) -> None:
        """Show the jobs from the configured CSV without modal dialogs.

        Runs at startup and whenever ``csv_path`` changes elsewhere (for
        example after "Reuse settings" in Activity, or from Campaign).
        """
        path = (self.context.settings.csv_path or "").strip()
        if not path:
            self._clear_rows()
            self.status_label.setText("No jobs CSV selected yet. Import a CSV or add a job.")
            return
        if not Path(path).is_file():
            self._clear_rows()
            self.status_label.setText(
                f"Jobs CSV not found: {Path(path).name}. Import a CSV to choose one."
            )
            return
        self._load_csv_file(path, quiet=True, notify=False)

    def _clear_rows(self) -> None:
        if self.drawer.is_open():
            self.drawer.close_drawer()
        self._editor_row = None
        self.table.setSortingEnabled(False)
        self.model.setRowCount(0)
        self.table.setSortingEnabled(True)
        self._update_badge()
        self._update_empty_state()

    # -- model helpers ----------------------------------------------------
    def _add_row(self, values: list[str] | None = None, update_status: bool = True) -> int:
        items = []
        for column in range(len(KEYS)):
            value = values[column] if values and column < len(values) else ""
            item = QStandardItem(str(value))
            item.setEditable(False)
            if column == DESCRIPTION_COLUMN:
                item.setToolTip(str(value))
            items.append(item)
        self.model.appendRow(items)
        row = self.model.rowCount() - 1
        if update_status:
            self._update_badge()
            self._update_empty_state()
        return row

    def _row_values(self, row: int) -> list[str]:
        values: list[str] = []
        for column in range(len(KEYS)):
            item = self.model.item(row, column)
            values.append(item.text() if item is not None else "")
        return values

    def _selected_source_rows(self) -> list[int]:
        selection = self.table.selectionModel()
        if selection is None:
            return []
        return sorted(
            {self.proxy.mapToSource(index).row() for index in selection.selectedRows()},
            reverse=True,
        )

    def _remove_row(self, row: int) -> None:
        if row < 0 or row >= self.model.rowCount():
            return
        self.model.removeRow(row)
        self._update_badge()
        self._update_empty_state()

    def _remove_selected(self) -> None:
        for row in self._selected_source_rows():
            self.model.removeRow(row)
        self._update_badge()
        self._update_empty_state()

    def _duplicate_selected(self) -> None:
        rows = sorted(self._selected_source_rows())
        for row in rows:
            self._add_row(self._row_values(row), update_status=False)
        self._update_badge()
        self._update_empty_state()

    def _apply_filter(self, text: str) -> None:
        self.proxy.setFilterFixedString(text)
        self._update_badge()
        self._update_empty_state()

    def _update_badge(self) -> None:
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        if shown == total:
            text = f"{total} {'job' if total == 1 else 'jobs'}"
        else:
            text = f"{shown} of {total} jobs"
        self.count_badge.set_status(text, "neutral")

    def _update_empty_state(self) -> None:
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        if total == 0:
            self.empty_state.set_icon("▤")
            self.empty_state.set_title("No jobs yet")
            self.empty_state.set_message(
                "Import a CSV or add a job to build your outreach queue."
            )
            self.empty_state.set_action("Import CSV", self.import_csv)
            self.table_stack.setCurrentWidget(self.empty_state)
        elif shown == 0:
            self.empty_state.set_icon("⌕")
            self.empty_state.set_title("No matching jobs")
            self.empty_state.set_message("Try a different search term.")
            self.empty_state.set_action("Clear search", self.search_edit.clear)
            self.table_stack.setCurrentWidget(self.empty_state)
        else:
            self.table_stack.setCurrentIndex(0)

    # -- table handlers ---------------------------------------------------
    def _add_job(self) -> None:
        """Append an empty row and open it in the editor drawer."""
        if self.search_edit.text():
            self.search_edit.clear()
        row = self._add_row(["", "", "", ""])
        self.table.clearSelection()
        proxy_index = self.proxy.mapFromSource(self.model.index(row, 0))
        if proxy_index.isValid():
            self.table.selectRow(proxy_index.row())
        self.status_label.setText("New job: fill in the details and press Save.")
        self.open_editor(row)
        self.company_edit.setFocus()

    def _on_table_clicked(self, index) -> None:
        if not index.isValid():
            return
        source = self.proxy.mapToSource(index)
        if source.isValid():
            self.open_editor(source.row())

    # -- editor drawer ----------------------------------------------------
    def _on_editor_changed(self, *_args) -> None:
        if self._loading_editor:
            return
        self._set_dirty(True)

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = bool(dirty)
        self.unsaved_label.setVisible(self._dirty)
        self.save_job_btn.setEnabled(self._dirty)

    def open_editor(self, row: int) -> None:
        if row < 0 or row >= self.model.rowCount():
            return
        self._editor_row = row
        self._editor_is_new = not any(
            value.strip() for value in self._row_values(row)
        )
        self._loading_editor = True
        try:
            company, role, email, description = self._row_values(row)
            self.company_edit.setText(company)
            self.role_edit.setText(role)
            self.hr_email_edit.setText(email)
            self.description_edit.setPlainText(description)
        finally:
            self._loading_editor = False
        self.drawer.set_title("New job" if self._editor_is_new else "Edit job")
        self._set_dirty(self._editor_is_new)
        self.drawer.open()

    def _current_editor_values(self) -> list[str]:
        return [
            self.company_edit.text().strip(),
            self.role_edit.text().strip(),
            self.hr_email_edit.text().strip(),
            self.description_edit.toPlainText().strip(),
        ]

    def _save_editor(self) -> None:
        if self._editor_row is None or self._editor_row >= self.model.rowCount():
            return
        values = self._current_editor_values()
        row = self._editor_row
        for column, value in enumerate(values):
            item = self.model.item(row, column)
            if item is None:
                item = QStandardItem("")
                item.setEditable(False)
                self.model.setItem(row, column, item)
            item.setText(value)
            if column == DESCRIPTION_COLUMN:
                item.setToolTip(value)
        self._editor_is_new = False
        self._set_dirty(False)
        self.drawer.set_title("Edit job")
        self._update_badge()
        self._update_empty_state()
        self.status_label.setText(f"Saved changes to row {row + 1}.")

    def _delete_editor_row(self) -> None:
        if self._editor_row is None:
            return
        row = self._editor_row
        self._editor_row = None
        self.drawer.close_drawer()
        self._remove_row(row)

    def _duplicate_editor_row(self) -> None:
        if self._editor_row is None or self._editor_row >= self.model.rowCount():
            return
        values = self._current_editor_values()
        new_row = self._add_row(values)
        self.table.selectRow(self.proxy.mapFromSource(self.model.index(new_row, 0)).row())
        self.open_editor(new_row)
        self._set_dirty(True)

    def _on_drawer_closed(self) -> None:
        row = self._editor_row
        self._editor_row = None
        self._editor_is_new = False
        self._set_dirty(False)
        if row is not None and 0 <= row < self.model.rowCount():
            if not any(value.strip() for value in self._row_values(row)):
                self._remove_row(row)

    # -- drag & drop ------------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._csv_from_mime(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        path = self._csv_from_mime(event.mimeData())
        if path:
            self._set_csv_path(path)
            self.load_csv()
            event.acceptProposedAction()

    @staticmethod
    def _csv_from_mime(mime) -> str | None:
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            path = url.toLocalFile()
            if path and path.lower().endswith(".csv"):
                return path
        return None

    # -- actions ----------------------------------------------------------
    def _set_csv_path(self, path: str) -> None:
        self.path_field.set_path(path)
        # The caller loads the file itself (with error dialogs); avoid a
        # duplicate quiet load triggered by the settingChanged signal.
        self._syncing_csv_path = True
        try:
            self.state.update_setting("csv_path", path)
        finally:
            self._syncing_csv_path = False

    def import_csv(self) -> None:
        """Choose a jobs CSV (the only place this file is chosen) and load it."""
        start = self.context.settings.csv_path.strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Import jobs CSV", start, "CSV files (*.csv)"
        )
        if not path:
            return
        self._set_csv_path(path)
        self.load_csv()

    # Backwards-compatible alias used by the File menu/tests.
    def open_csv(self) -> None:
        self.import_csv()

    def load_csv(self) -> None:
        path = (self.context.settings.csv_path or "").strip()
        if not path:
            QMessageBox.warning(self, "Jobs", "Please choose a jobs CSV first.")
            return
        self._load_csv_file(path, quiet=False)

    def _load_csv_file(self, path: str, *, quiet: bool = False, notify: bool = True) -> bool:
        try:
            jobs = load_jobs(path)
        except Exception as exc:  # noqa: BLE001 - show any CSV problem to the user
            if quiet:
                self.status_label.setText(f"Could not load {Path(path).name}: {exc}")
            else:
                QMessageBox.critical(self, "Could not load jobs", str(exc))
            return False
        if self.drawer.is_open():
            self.drawer.close_drawer()
        self._editor_row = None
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        try:
            self.model.setRowCount(0)
            for job in jobs:
                self._add_row([job.get(key, "") for key in KEYS], update_status=False)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.setSortingEnabled(True)
        self._update_badge()
        self._update_empty_state()
        self.status_label.setText(f"Loaded {len(jobs)} job(s) from {Path(path).name}.")
        if notify:
            self.state.notify_data_changed()
        return True

    def _collect(self) -> list[dict[str, str]]:
        jobs: list[dict[str, str]] = []
        seen_emails: dict[str, int] = {}
        for row in range(self.model.rowCount()):
            values = [value.strip() for value in self._row_values(row)]
            if not any(values):
                continue
            missing = [COLUMNS[i] for i, value in enumerate(values) if not value]
            if missing:
                raise ValueError(
                    f"Row {row + 1} is missing: {', '.join(missing)}. "
                    "Fill every field or remove the row."
                )
            email = values[2].lower()
            if email in seen_emails:
                raise ValueError(
                    f"Duplicate HR email '{values[2]}' in rows "
                    f"{seen_emails[email]} and {row + 1}. Remove one of them first."
                )
            seen_emails[email] = row + 1
            jobs.append(dict(zip(KEYS, values, strict=False)))
        return jobs

    def export_csv(self) -> None:
        path = self.context.settings.csv_path.strip()
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "Export jobs CSV", str(Path.home() / "jobs.csv"), "CSV files (*.csv)"
            )
            if not path:
                return
            self._set_csv_path(path)
        try:
            jobs = self._collect()
            save_jobs(path, jobs)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not save jobs", str(exc))
            return
        self._update_badge()
        self.status_label.setText(f"Saved {len(jobs)} job(s) to {Path(path).name}.")
        self.state.notify_data_changed()

    # Backwards-compatible alias.
    def save_csv(self) -> None:
        self.export_csv()


__all__ = ["COLUMNS", "DESCRIPTION_COLUMN", "KEYS", "JobsPage"]
