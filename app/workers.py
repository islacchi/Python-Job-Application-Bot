"""Background task helpers built on Qt's global thread pool."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Signal, Slot


class WorkerSignals(QObject):
    """Signals emitted from a background worker."""

    started = Signal()
    finished = Signal()
    error = Signal(str)
    result = Signal(object)
    log = Signal(str, str)
    progress = Signal(int, int)
    draft = Signal(object, object)
    outcome = Signal(object)


class TaskWorker(QRunnable):
    """Run ``fn(*args, **kwargs)`` in the thread pool and emit the result."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:  # pragma: no cover - exercised through the UI
        self.signals.started.emit()
        try:
            result = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # noqa: BLE001 - surfaced through the signal
            self.signals.error.emit(str(exc))
        else:
            self.signals.result.emit(result)
        finally:
            self.signals.finished.emit()
