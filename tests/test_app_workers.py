"""Tests for background worker bridging (no threads pool needed)."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt

from app.workers import BatchWorker, _QtBatchCallbacks
from src.batch import RunOptions

JOB = {"company": "Acme", "role": "Dev", "hr_email": "hr@acme.test", "job_description": ""}


def make_worker() -> BatchWorker:
    return BatchWorker(RunOptions(resume_path="r.pdf", csv_path="jobs.csv", db_path="app.db"))


def test_decide_roundtrip_uses_edited_result():
    worker = make_worker()
    result = {"subject": "old", "body": "old body"}
    draft_seen = threading.Event()
    worker.signals.draft.connect(
        lambda job, draft: draft_seen.set(),
        Qt.ConnectionType.DirectConnection,
    )
    decisions: list[str] = []

    thread = threading.Thread(
        target=lambda: decisions.append(_QtBatchCallbacks(worker).decide(JOB, result))
    )
    thread.start()
    assert draft_seen.wait(2)
    worker.resolve_draft("send", {"subject": "new", "body": "new body"})
    thread.join(2)

    assert not thread.is_alive()
    assert decisions == ["send"]
    assert result == {"subject": "new", "body": "new body"}


def test_decide_returns_quit_when_cancelled():
    worker = make_worker()
    worker.cancel()
    assert _QtBatchCallbacks(worker).decide(JOB, {}) == "quit"


def test_decide_skip_without_edits():
    worker = make_worker()
    result = {"subject": "keep"}
    draft_seen = threading.Event()
    worker.signals.draft.connect(
        lambda job, draft: draft_seen.set(),
        Qt.ConnectionType.DirectConnection,
    )
    decisions: list[str] = []
    thread = threading.Thread(
        target=lambda: decisions.append(_QtBatchCallbacks(worker).decide(JOB, result))
    )
    thread.start()
    assert draft_seen.wait(2)
    worker.resolve_draft("skip")
    thread.join(2)
    assert decisions == ["skip"]
    assert result == {"subject": "keep"}
