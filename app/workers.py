"""Background task helpers built on Qt's global thread pool."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from src.batch import BatchCallbacks, JobOutcome, RunOptions, RunSummary, run_batch


class WorkerSignals(QObject):
    """Signals emitted from a background worker."""

    started = Signal()
    finished = Signal()
    error = Signal(str)
    result = Signal(object)
    log = Signal(str, str)
    progress = Signal(int, int)
    evaluated = Signal(object, object)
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


class BatchWorker(QRunnable):
    """Run a batch in the thread pool, bridging decisions to the UI thread."""

    def __init__(self, options: RunOptions) -> None:
        super().__init__()
        self.options = options
        self.signals = WorkerSignals()
        self._cancel = Event()
        self._decision_ready = Event()
        self._decision = "skip"
        self._edited_result: dict[str, Any] | None = None
        self.setAutoDelete(True)

    # -- called from the UI thread ---------------------------------------
    def cancel(self) -> None:
        self._cancel.set()
        self._decision_ready.set()

    def resolve_draft(self, decision: str, result: dict[str, Any] | None = None) -> None:
        self._decision = decision
        self._edited_result = result
        self._decision_ready.set()

    # -- worker thread ----------------------------------------------------
    @Slot()
    def run(self) -> None:  # pragma: no cover - exercised through the UI
        self.signals.started.emit()
        try:
            summary = run_batch(self.options, _QtBatchCallbacks(self), self._cancel)
        except Exception as exc:  # noqa: BLE001 - surfaced through the signal
            self.signals.error.emit(str(exc))
        else:
            self.signals.result.emit(summary)
        finally:
            self.signals.finished.emit()


class _QtBatchCallbacks(BatchCallbacks):
    """Translate pipeline callbacks into Qt signals."""

    def __init__(self, worker: BatchWorker) -> None:
        self.worker = worker

    def log(self, message: str, level: str = "info") -> None:
        self.worker.signals.log.emit(message, level)

    def progress(self, index: int, total: int) -> None:
        self.worker.signals.progress.emit(index, total)

    def evaluated(self, job: dict[str, str], result: dict[str, Any]) -> None:
        self.worker.signals.evaluated.emit(job, result)

    def decide(self, job: dict[str, str], result: dict[str, Any]) -> str:
        if self.worker._cancel.is_set():
            return "quit"
        self.worker._decision_ready.clear()
        self.worker._decision = "skip"
        self.worker._edited_result = None
        self.worker.signals.draft.emit(job, result)
        while not self.worker._decision_ready.wait(0.2):
            if self.worker._cancel.is_set():
                return "quit"
        if self.worker._cancel.is_set():
            return "quit"
        if self.worker._edited_result:
            result.update(self.worker._edited_result)
        return self.worker._decision

    def outcome(self, outcome: JobOutcome) -> None:
        self.worker.signals.outcome.emit(outcome)


__all__ = [
    "BatchWorker",
    "TaskWorker",
    "WorkerSignals",
    "RunOptions",
    "RunSummary",
]
