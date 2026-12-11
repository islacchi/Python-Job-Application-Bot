"""Jobs tab: load, edit and save the jobs CSV queue."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.context import AppContext
from src.batch import load_jobs, save_jobs

COLUMNS = ["Company", "Role", "HR email", "Job description"]
KEYS = ["company", "role", "hr_email", "job_description"]


class JobsTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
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

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 170)
        self.table.setColumnWidth(1, 190)
        self.table.setColumnWidth(2, 210)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.add_btn = QPushButton("Add job")
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.setProperty("danger", True)
        self.save_btn = QPushButton("Save CSV")
        self.save_btn.setProperty("accent", True)
        buttons.addWidget(self.add_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        self.status_label = QLabel("No jobs loaded.")
        self.status_label.setProperty("muted", True)
        buttons.addWidget(self.status_label)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

    def _connect(self) -> None:
        self.browse_btn.clicked.connect(self._browse)
        self.load_btn.clicked.connect(self._load)
        self.add_btn.clicked.connect(self._add_row)
        self.remove_btn.clicked.connect(self._remove_selected)
        self.save_btn.clicked.connect(self._save)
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

    # -- table helpers ----------------------------------------------------
    def _add_row(self, values: list[str] | None = None) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, key in enumerate(KEYS):
            value = values[column] if values and column < len(values) else ""
            self.table.setItem(row, column, QTableWidgetItem(value))

    def _remove_selected(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)
        self._update_status()

    def _collect(self) -> list[dict[str, str]]:
        jobs: list[dict[str, str]] = []
        for row in range(self.table.rowCount()):
            values = []
            for column in range(len(KEYS)):
                item = self.table.item(row, column)
                values.append((item.text() if item else "").strip())
            if not any(values):
                continue
            missing = [COLUMNS[i] for i, value in enumerate(values) if not value]
            if missing:
                raise ValueError(
                    f"Row {row + 1} is missing: {', '.join(missing)}. "
                    "Fill every field or remove the row."
                )
            jobs.append(dict(zip(KEYS, values)))
        return jobs

    def _update_status(self) -> None:
        self.status_label.setText(f"{self.table.rowCount()} row(s) in the table.")

    # -- actions ----------------------------------------------------------
    def _browse(self) -> None:
        start = self.path_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Select jobs CSV", start, "CSV files (*.csv)")
        if path:
            self.path_edit.setText(path)
            self._path_committed()
            self._load()

    def _load(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Jobs", "Please choose a jobs CSV first.")
            return
        try:
            jobs = load_jobs(path)
        except Exception as exc:  # noqa: BLE001 - show any CSV problem to the user
            QMessageBox.critical(self, "Could not load jobs", str(exc))
            return
        self.table.setRowCount(0)
        for job in jobs:
            self._add_row([job.get(key, "") for key in KEYS])
        self._update_status()
        self.status_label.setText(f"Loaded {len(jobs)} job(s) from {Path(path).name}.")

    def _save(self) -> None:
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
