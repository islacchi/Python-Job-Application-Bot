"""Jobs tab: load, edit, filter and save the jobs CSV queue."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.context import AppContext
from src.batch import load_jobs, save_jobs

COLUMNS = ["Company", "Role", "HR email", "Job description"]
KEYS = ["company", "role", "hr_email", "job_description"]
DESCRIPTION_COLUMN = 3


class _NoEditorDelegate(QStyledItemDelegate):
    """Keep the description cell out of inline edit mode (dialog handles it)."""

    def createEditor(self, parent, option, index):  # noqa: N802 - Qt API
        return None


class JobDescriptionDialog(QDialog):
    """Multiline editor for a job description cell."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit job description")
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        self.editor = QPlainTextEdit(text)
        self.editor.setPlaceholderText("Paste or edit the job description…")
        layout.addWidget(self.editor)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.editor.setFocus()

    def text(self) -> str:
        return self.editor.toPlainText().strip()


class JobsTab(QWidget):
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

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Path to jobs CSV")
        self.browse_btn = QPushButton("Browse…")
        self.load_btn = QPushButton("Load")
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_btn)
        row.addWidget(self.load_btn)
        layout.addLayout(row)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter by company, role, email or description…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setToolTip("Filter the table without changing the CSV")
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        self.model = QStandardItemModel(0, len(COLUMNS), self)
        self.model.setHorizontalHeaderLabels(COLUMNS)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setToolTip("Double-click a job description to edit it in a larger editor")
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 170)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 210)
        self.table.setItemDelegateForColumn(DESCRIPTION_COLUMN, _NoEditorDelegate(self.table))
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.add_btn = QPushButton("Add job")
        self.duplicate_btn = QPushButton("Duplicate")
        self.duplicate_btn.setToolTip("Append copies of the selected rows")
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.setToolTip("Remove the selected rows from the table")
        self.remove_btn.setProperty("danger", True)
        self.save_btn = QPushButton("Save CSV")
        self.save_btn.setProperty("accent", True)
        buttons.addWidget(self.add_btn)
        buttons.addWidget(self.duplicate_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        self.status_label = QLabel("No jobs loaded.")
        self.status_label.setProperty("muted", True)
        buttons.addWidget(self.status_label)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

    def _connect(self) -> None:
        self.browse_btn.clicked.connect(self.open_csv)
        self.load_btn.clicked.connect(self.load_csv)
        self.add_btn.clicked.connect(lambda: self._add_row())
        self.duplicate_btn.clicked.connect(self._duplicate_selected)
        self.remove_btn.clicked.connect(self._remove_selected)
        self.save_btn.clicked.connect(self.save_csv)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.table.doubleClicked.connect(self._edit_description)
        self.path_edit.editingFinished.connect(self._path_committed)
        self.context.settingChanged.connect(self._on_setting_changed)

    # -- state ------------------------------------------------------------
    def _refresh_path(self) -> None:
        self.path_edit.setText(self.context.settings.csv_path)

    def _on_setting_changed(self, name: str) -> None:
        if name == "csv_path" and self.path_edit.text() != self.context.settings.csv_path:
            self.path_edit.setText(self.context.settings.csv_path)

    def _path_committed(self) -> None:
        self.context.update_setting("csv_path", self.path_edit.text().strip())

    def _apply_filter(self, text: str) -> None:
        self.proxy.setFilterFixedString(text)
        self._update_status()

    # -- table helpers ----------------------------------------------------
    def _add_row(self, values: list[str] | None = None, update_status: bool = True) -> None:
        items = []
        for column in range(len(KEYS)):
            value = values[column] if values and column < len(values) else ""
            item = QStandardItem(value)
            if column == DESCRIPTION_COLUMN:
                item.setToolTip(value)
            items.append(item)
        self.model.appendRow(items)
        if update_status:
            self._update_status()

    def _selected_source_rows(self) -> list[int]:
        selection = self.table.selectionModel()
        if selection is None:
            return []
        return sorted(
            {self.proxy.mapToSource(index).row() for index in selection.selectedRows()},
            reverse=True,
        )

    def _remove_selected(self) -> None:
        for row in self._selected_source_rows():
            self.model.removeRow(row)
        self._update_status()

    def _duplicate_selected(self) -> None:
        for row in sorted(self._selected_source_rows()):
            values = []
            for column in range(len(KEYS)):
                item = self.model.item(row, column)
                values.append(item.text() if item is not None else "")
            self._add_row(values, update_status=False)
        self._update_status()

    def _edit_description(self, index) -> None:
        source = self.proxy.mapToSource(index)
        if source.column() != DESCRIPTION_COLUMN:
            return
        item = self.model.itemFromIndex(source)
        if item is None:
            return
        dialog = JobDescriptionDialog(item.text(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            text = dialog.text()
            item.setText(text)
            item.setToolTip(text)

    def _collect(self) -> list[dict[str, str]]:
        jobs: list[dict[str, str]] = []
        seen_emails: dict[str, int] = {}
        for row in range(self.model.rowCount()):
            values = []
            for column in range(len(KEYS)):
                item = self.model.item(row, column)
                values.append((item.text() if item is not None else "").strip())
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

    def _update_status(self) -> None:
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        if shown == total:
            self.status_label.setText(f"{total} job(s).")
        else:
            self.status_label.setText(f"{shown} of {total} job(s) shown.")

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._csv_from_mime(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        path = self._csv_from_mime(event.mimeData())
        if path:
            self.path_edit.setText(path)
            self._path_committed()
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
    def open_csv(self) -> None:
        start = self.path_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select jobs CSV", start, "CSV files (*.csv)")
        if path:
            self.path_edit.setText(path)
            self._path_committed()
            self.load_csv()

    def load_csv(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Jobs", "Please choose a jobs CSV first.")
            return
        try:
            jobs = load_jobs(path)
        except Exception as exc:  # noqa: BLE001 - show any CSV problem to the user
            QMessageBox.critical(self, "Could not load jobs", str(exc))
            return
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        try:
            self.model.setRowCount(0)
            for job in jobs:
                self._add_row([job.get(key, "") for key in KEYS], update_status=False)
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.setSortingEnabled(True)
        self._update_status()
        self.status_label.setText(f"Loaded {len(jobs)} job(s) from {Path(path).name}.")

    def save_csv(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Jobs", "Please choose a jobs CSV path first.")
            return
        try:
            jobs = self._collect()
            save_jobs(path, jobs)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Could not save jobs", str(exc))
            return
        self._update_status()
        self.status_label.setText(f"Saved {len(jobs)} job(s) to {Path(path).name}.")
