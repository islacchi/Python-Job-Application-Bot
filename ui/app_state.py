"""Single shared application state service for every page.

``AppState`` wraps the existing :class:`app.context.AppContext` (settings,
database connections, extracted resume text) and adds the UI-visible runtime
signals the redesigned pages share: setting changes, run progress for the
status bar, data invalidations and run completion.
"""

from __future__ import annotations

import sqlite3

from PySide6.QtCore import QObject, Signal

from app.context import AppContext
from app.settings import AppSettings


class AppState(QObject):
    """Single source of truth for settings and UI runtime state."""

    settingChanged = Signal(str)
    runFinished = Signal()
    runStateChanged = Signal()
    dataChanged = Signal()

    def __init__(self, context: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._running = False
        self._run_index = 0
        self._run_total = 0
        context.settingChanged.connect(self._on_context_setting_changed)
        context.runFinished.connect(self._on_context_run_finished)

    # -- delegated context API ---------------------------------------------
    @property
    def settings(self) -> AppSettings:
        return self.context.settings

    @property
    def history(self) -> sqlite3.Connection:
        return self.context.history

    @property
    def resume_text(self) -> str:
        return self.context.resume_text

    @resume_text.setter
    def resume_text(self, value: str) -> None:
        self.context.resume_text = value

    @property
    def resume_method(self) -> str:
        return self.context.resume_method

    @resume_method.setter
    def resume_method(self, value: str) -> None:
        self.context.resume_method = value

    def applications(self) -> sqlite3.Connection:
        return self.context.applications()

    def update_setting(self, name: str, value: object, persist: bool = True) -> None:
        """Persist and broadcast a setting change through the shared service."""
        self.context.update_setting(name, value, persist=persist)

    def close(self) -> None:
        self.context.close()

    # -- run progress (status bar) ------------------------------------------
    def set_run_started(self) -> None:
        self._running = True
        self._run_index = 0
        self._run_total = 0
        self.runStateChanged.emit()

    def set_run_progress(self, index: int, total: int) -> None:
        self._running = True
        self._run_index = max(0, int(index))
        self._run_total = max(0, int(total))
        self.runStateChanged.emit()

    def set_run_finished(self) -> None:
        if not self._running and self._run_index == 0 and self._run_total == 0:
            return
        self._running = False
        self._run_index = 0
        self._run_total = 0
        self.runStateChanged.emit()

    def is_running(self) -> bool:
        return self._running

    def activity_text(self) -> str:
        if self._running:
            if self._run_total > 0:
                return f"Running {self._run_index} of {self._run_total}"
            return "Running…"
        return "Idle"

    # -- notifications ------------------------------------------------------
    def notify_data_changed(self) -> None:
        """Tell every page that applications/runs/schedules changed."""
        self.dataChanged.emit()

    def _on_context_setting_changed(self, name: str) -> None:
        self.settingChanged.emit(name)

    def _on_context_run_finished(self) -> None:
        self.set_run_finished()
        self.runFinished.emit()
        self.dataChanged.emit()


__all__ = ["AppState"]
