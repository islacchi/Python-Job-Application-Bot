"""Shared desktop application state."""

from __future__ import annotations

import sqlite3
from typing import Optional

from PySide6.QtCore import QObject, Signal

from app import database
from app.settings import AppSettings
from src.db import init_db


class AppContext(QObject):
    """State shared by all tabs: settings, connections and extracted resume."""

    settingChanged = Signal(str)
    runFinished = Signal()

    def __init__(
        self,
        settings: AppSettings,
        history_conn: sqlite3.Connection,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.history = history_conn
        self.resume_text: str = ""
        self.resume_method: str = ""
        self._applications_conn: Optional[sqlite3.Connection] = None
        self._applications_path: Optional[str] = None

    def applications(self) -> sqlite3.Connection:
        """Lazily open (and reuse) the pipeline database connection."""
        path = self.settings.db_path
        if self._applications_conn is None or self._applications_path != path:
            self._close_applications()
            self._applications_conn = init_db(path)
            self._applications_path = path
        return self._applications_conn

    def update_setting(self, name: str, value: object, persist: bool = True) -> None:
        if getattr(self.settings, name, None) == value:
            return
        setattr(self.settings, name, value)
        if name == "db_path":
            self._close_applications()
        if persist:
            database.set_setting(self.history, f"app.{name}", str(value))
        self.settingChanged.emit(name)

    def _close_applications(self) -> None:
        if self._applications_conn is not None:
            self._applications_conn.close()
            self._applications_conn = None
            self._applications_path = None

    def close(self) -> None:
        self._close_applications()
