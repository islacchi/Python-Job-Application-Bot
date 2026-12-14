"""Tests for scheduled runs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import database, scheduler
from src.batch import RunOptions


@pytest.fixture()
def conn(tmp_path):
    connection = database.init_history_db(tmp_path / "history.db")
    yield connection
    connection.close()


def make_options(**overrides) -> RunOptions:
    values = dict(
        resume_path="resume.pdf",
        csv_path="jobs.csv",
        db_path="applications.db",
        min_score=42,
        send=True,
        cover_tone="friendly",
        cover_length="short",
        evaluate_workers=3,
    )
    values.update(overrides)
    return RunOptions(**values)


def test_options_roundtrip():
    options = make_options()
    restored = scheduler.options_from_json(scheduler.options_to_json(options))
    assert restored == options


def test_options_from_json_ignores_unknown_keys():
    restored = scheduler.options_from_json('{"resume_path": "r", "csv_path": "c", "db_path": "d", "bogus": 1}')
    assert restored.resume_path == "r"
    assert not hasattr(restored, "bogus")


def test_utc_iso_roundtrip():
    now = datetime.now().astimezone()
    text = scheduler.to_utc_iso(now)
    assert text.endswith("+00:00")
    assert abs((scheduler.from_utc_iso(text) - now).total_seconds()) < 1


def test_check_starts_due_run(qapp, conn):
    started = []
    sched = scheduler.RunScheduler(conn, can_start=lambda: True, start=started.append)
    sched.timer.stop()
    options = make_options()
    sched.schedule(options, datetime.now(timezone.utc) - timedelta(seconds=30))
    rows = sched.check(now=datetime.now(timezone.utc))
    assert len(rows) == 1
    assert started == [options]
    assert database.list_scheduled_runs(conn)[0]["status"] == "started"


def test_check_marks_missed_runs(qapp, conn):
    started = []
    sched = scheduler.RunScheduler(conn, can_start=lambda: True, start=started.append)
    sched.timer.stop()
    sched.schedule(make_options(), datetime.now(timezone.utc) - timedelta(hours=1))
    rows = sched.check(now=datetime.now(timezone.utc))
    assert rows == []
    assert started == []
    assert database.list_scheduled_runs(conn)[0]["status"] == "missed"


def test_check_waits_while_busy(qapp, conn):
    sched = scheduler.RunScheduler(conn, can_start=lambda: False, start=lambda options: None)
    sched.timer.stop()
    sched.schedule(make_options(), datetime.now(timezone.utc) - timedelta(seconds=30))
    assert sched.check(now=datetime.now(timezone.utc)) == []
    assert database.list_scheduled_runs(conn)[0]["status"] == "pending"


def test_check_ignores_future_runs(qapp, conn):
    sched = scheduler.RunScheduler(conn, can_start=lambda: True, start=lambda options: None)
    sched.timer.stop()
    sched.schedule(make_options(), datetime.now(timezone.utc) + timedelta(hours=1))
    assert sched.check(now=datetime.now(timezone.utc)) == []


def test_cancel_scheduled_run(conn):
    schedule_id = database.schedule_run(conn, "2026-01-01T00:00:00+00:00", "{}")
    assert database.cancel_scheduled_run(conn, schedule_id)
    assert not database.cancel_scheduled_run(conn, schedule_id)
    assert database.list_scheduled_runs(conn)[0]["status"] == "cancelled"


def test_mark_scheduled_run_rejects_unknown_status(conn):
    schedule_id = database.schedule_run(conn, "2026-01-01T00:00:00+00:00", "{}")
    try:
        database.mark_scheduled_run(conn, schedule_id, "bogus")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
