"""Persisted one-off scheduling for batch runs."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, fields
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, QTimer, Signal

from app import database
from src.batch import RunOptions

GRACE_MINUTES = 10
CHECK_INTERVAL_MS = 15_000


def to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(timezone.utc).isoformat()


def from_utc_iso(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone()


def options_to_json(options: RunOptions) -> str:
    return json.dumps(asdict(options))


def options_from_json(text: str) -> RunOptions:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Scheduled run options must be a JSON object.")
    allowed = {item.name for item in fields(RunOptions)}
    return RunOptions(**{key: value for key, value in data.items() if key in allowed})


class RunScheduler(QObject):
    """Checks pending schedules and starts runs when they are due."""

    started = Signal(object)
    missed = Signal(object)
    changed = Signal()

    def __init__(
        self,
        conn,
        can_start: Callable[[], bool],
        start: Callable[[RunOptions], None],
        grace_minutes: int = GRACE_MINUTES,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.conn = conn
        self.can_start = can_start
        self.start = start
        self.grace_minutes = grace_minutes
        self._active = True
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL_MS)
        self.timer.timeout.connect(self.check)
        self.timer.start()

    def stop(self) -> None:
        self._active = False
        self.timer.stop()

    def schedule(self, options: RunOptions, run_at: datetime) -> int:
        schedule_id = database.schedule_run(
            self.conn, to_utc_iso(run_at), options_to_json(options)
        )
        self.changed.emit()
        return schedule_id

    def check(self, now: datetime | None = None) -> list[dict]:
        if not self._active or not self.can_start():
            return []
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        rows = database.due_scheduled_runs(self.conn, current.isoformat())
        started: list[dict] = []
        for row in rows:
            run_at = from_utc_iso(row["run_at"]).astimezone(timezone.utc)
            if current - run_at > timedelta(minutes=self.grace_minutes):
                database.mark_scheduled_run(self.conn, int(row["id"]), "missed")
                self.missed.emit(row)
                continue
            try:
                options = options_from_json(row["options_json"])
            except (ValueError, TypeError) as exc:
                database.mark_scheduled_run(self.conn, int(row["id"]), "failed")
                self.missed.emit({**row, "error": str(exc)})
                continue
            database.mark_scheduled_run(self.conn, int(row["id"]), "started")
            self.start(options)
            self.started.emit(row)
            started.append(row)
            break  # one run at a time
        if rows:
            self.changed.emit()
        return started
