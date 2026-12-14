"""Tests for the reusable batch pipeline."""

from __future__ import annotations

from pathlib import Path
from threading import Event

import pytest

from src import batch
from src.batch import BatchCallbacks, RunOptions, load_jobs, run_batch, save_jobs

CSV_HEADER = "company,role,hr_email,job_description\n"


def write_csv(tmp_path: Path, rows: str = "Acme,Dev,hr@acme.test,Build things\n") -> Path:
    path = tmp_path / "jobs.csv"
    path.write_text(CSV_HEADER + rows, encoding="utf-8")
    return path


def make_options(tmp_path: Path, **overrides) -> RunOptions:
    values = dict(
        resume_path=str(tmp_path / "resume.pdf"),
        csv_path=str(write_csv(tmp_path)),
        db_path=str(tmp_path / "applications.db"),
        min_score=70,
    )
    values.update(overrides)
    return RunOptions(**values)


@pytest.fixture()
def fake_pipeline(monkeypatch):
    """Replace the heavy pipeline functions with controllable fakes."""
    state = {
        "sent": [],
        "logged": [],
        "already_sent": set(),
        "evaluate_error": None,
        "send_error": None,
        "log_error": None,
        "results": {},
        "evaluate_calls": [],
    }

    def fake_extract(path, conn=None, force_ocr=False, min_chars=100):
        return "Jane Doe\nPython developer", "pypdf"

    def fake_evaluate(resume_text, job, model=None, tone=None, length=None):
        state["evaluate_calls"].append({"model": model, "tone": tone, "length": length})
        if state["evaluate_error"]:
            raise state["evaluate_error"]
        default = {
            "applicant_name": "Jane Doe",
            "fit_score": 90,
            "matched_skills": ["Python"],
            "subject": f"Application for {job['role']}",
            "body": "Hello, I am interested.",
        }
        return dict(state["results"].get(job["hr_email"], default))

    def fake_send(**kwargs):
        if state["send_error"]:
            raise state["send_error"]
        state["sent"].append(kwargs["recipient_email"])

    def fake_is_already_sent(conn, recipient):
        return recipient in state["already_sent"]

    def fake_log(conn, **kwargs):
        if state["log_error"]:
            raise state["log_error"]
        state["logged"].append(kwargs)
        return len(state["logged"])

    monkeypatch.setattr(batch, "extract_text_from_pdf", fake_extract)
    monkeypatch.setattr(batch, "evaluate_job", fake_evaluate)
    monkeypatch.setattr(batch, "send_email", fake_send)
    monkeypatch.setattr(batch, "is_already_sent", fake_is_already_sent)
    monkeypatch.setattr(batch, "log_application", fake_log)
    monkeypatch.setattr(batch, "init_db", lambda path: _FakeConn())
    return state


class _FakeConn:
    """In-memory SQLite connection with the real pipeline schema."""

    def __init__(self):
        import sqlite3

        from src.db import PIPELINE_MIGRATIONS
        from src.migrations import apply_migrations

        self._conn = sqlite3.connect(":memory:")
        apply_migrations(self._conn, PIPELINE_MIGRATIONS)

    def execute(self, *args, **kwargs):
        return self._conn.execute(*args, **kwargs)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


class RecordingCallbacks(BatchCallbacks):
    def __init__(self):
        self.logs = []
        self.evaluated_jobs = []
        self.outcomes = []
        self.progress_events = []
        self.decisions = []

    def log(self, message, level="info"):
        self.logs.append((level, message))

    def progress(self, index, total):
        self.progress_events.append((index, total))

    def evaluated(self, job, result):
        self.evaluated_jobs.append((job, result))

    def decide(self, job, result):
        return self.decisions.pop(0) if self.decisions else "send"

    def outcome(self, outcome):
        self.outcomes.append(outcome)


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------

def test_load_jobs_valid(tmp_path):
    path = write_csv(tmp_path, "Acme,Dev,hr@acme.test,Desc\n\n")
    jobs = load_jobs(path)
    assert len(jobs) == 1
    assert jobs[0]["company"] == "Acme"


def test_load_jobs_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_jobs(tmp_path / "missing.csv")


def test_load_jobs_missing_columns(tmp_path):
    path = tmp_path / "jobs.csv"
    path.write_text("company,role\nAcme,Dev\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        load_jobs(path)


def test_load_jobs_missing_value(tmp_path):
    path = write_csv(tmp_path, "Acme,,hr@acme.test,Desc\n")
    with pytest.raises(ValueError, match="Missing 'role'"):
        load_jobs(path)


def test_save_jobs_roundtrip(tmp_path):
    path = tmp_path / "out" / "jobs.csv"
    jobs = [{"company": "A", "role": "R", "hr_email": "e@x.test", "job_description": "D"}]
    save_jobs(path, jobs)
    assert load_jobs(path) == jobs


# ---------------------------------------------------------------------------
# run_batch
# ---------------------------------------------------------------------------

def test_run_batch_dry_run(tmp_path, fake_pipeline):
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)

    assert summary.dry_run == 1
    assert summary.sent == 0
    assert not summary.cancelled
    assert len(callbacks.evaluated_jobs) == 1
    assert callbacks.outcomes[0].status == "dry_run"
    assert fake_pipeline["logged"][0]["status"] == "dry_run"
    assert not fake_pipeline["sent"]


def test_run_batch_send(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    summary = run_batch(make_options(tmp_path, send=True))
    assert summary.sent == 1
    assert fake_pipeline["sent"] == ["hr@acme.test"]
    assert fake_pipeline["logged"][0]["status"] == "sent"


def test_run_batch_gmail_api_delivery(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    credentials = object()
    sent = []

    monkeypatch.setattr("src.gmail_api.load_credentials", lambda path: credentials)

    def fake_send_application(creds, **kwargs):
        assert creds is credentials
        sent.append(kwargs)
        return "message-id"

    monkeypatch.setattr("src.gmail_api.send_application", fake_send_application)

    summary = run_batch(
        make_options(
            tmp_path,
            send=True,
            delivery="gmail_api",
            gmail_token_path=str(tmp_path / "token.json"),
        )
    )
    assert summary.sent == 1
    assert sent[0]["recipient_email"] == "hr@acme.test"
    assert not fake_pipeline["sent"]  # SMTP path not used


def test_run_batch_gmail_api_not_connected(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setattr("src.gmail_api.load_credentials", lambda path: None)
    callbacks = RecordingCallbacks()
    summary = run_batch(
        make_options(tmp_path, send=True, delivery="gmail_api"),
        callbacks,
    )
    assert summary.sent == 0
    assert summary.skipped == 1
    assert "not connected" in callbacks.outcomes[0].error


def test_run_batch_low_score_skipped(tmp_path, fake_pipeline):
    fake_pipeline["results"]["hr@acme.test"] = {
        "applicant_name": "Jane",
        "fit_score": 10,
        "matched_skills": [],
        "subject": "S",
        "body": "B",
    }
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)
    assert summary.skipped == 1
    assert summary.dry_run == 0
    assert callbacks.outcomes[0].status == "skipped"
    assert not fake_pipeline["logged"]


def test_run_batch_already_sent_skipped(tmp_path, fake_pipeline):
    fake_pipeline["already_sent"].add("hr@acme.test")
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)
    assert summary.skipped == 1
    assert callbacks.outcomes[0].error == "Already sent"
    assert not callbacks.evaluated_jobs


def test_run_batch_evaluation_error_continues(tmp_path, fake_pipeline):
    fake_pipeline["evaluate_error"] = RuntimeError("API down")
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)
    assert summary.skipped == 1
    assert callbacks.outcomes[0].status == "error"
    assert any(level == "error" for level, _ in callbacks.logs)


def test_run_batch_error_category(tmp_path, fake_pipeline):
    fake_pipeline["evaluate_error"] = RuntimeError("429 RESOURCE_EXHAUSTED")
    callbacks = RecordingCallbacks()
    run_batch(make_options(tmp_path), callbacks)
    assert callbacks.outcomes[0].category == "quota"
    assert any("[error:quota]" in message for _, message in callbacks.logs)


def test_run_batch_send_error_logged(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    fake_pipeline["send_error"] = RuntimeError("SMTP down")
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path, send=True), callbacks)
    assert summary.sent == 0
    assert summary.skipped == 1
    assert callbacks.outcomes[0].status == "error"


def test_run_batch_send_log_failure_still_counts_sent(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    fake_pipeline["log_error"] = RuntimeError("disk full")
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path, send=True), callbacks)
    assert summary.sent == 1
    assert summary.skipped == 0
    assert callbacks.outcomes[0].status == "sent"
    assert "logging failed" in callbacks.outcomes[0].error


def test_run_batch_dry_run_log_failure(tmp_path, fake_pipeline):
    fake_pipeline["log_error"] = RuntimeError("disk full")
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)
    assert summary.dry_run == 0
    assert summary.skipped == 1
    assert callbacks.outcomes[0].status == "error"
    assert "Failed to log" in callbacks.outcomes[0].error


def test_run_batch_send_delay_between_messages(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    waits = []
    monkeypatch.setattr(
        batch, "_throttle_wait", lambda cancel, seconds: waits.append(seconds)
    )
    options = make_options(tmp_path, send=True, send_delay=3.0)
    Path(options.csv_path).write_text(
        CSV_HEADER + "Acme,Dev,hr@acme.test,D\nBeta,QA,qa@beta.test,D2\n",
        encoding="utf-8",
    )
    summary = run_batch(options)
    assert summary.sent == 2
    assert waits == [3.0]


def test_run_batch_daily_send_cap(tmp_path, fake_pipeline, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "secret")
    counts = iter([0, 1])
    monkeypatch.setattr(batch, "count_sent_since", lambda conn, since: next(counts))
    options = make_options(tmp_path, send=True, max_sends_per_day=1)
    Path(options.csv_path).write_text(
        CSV_HEADER + "Acme,Dev,hr@acme.test,D\nBeta,QA,qa@beta.test,D2\n",
        encoding="utf-8",
    )
    callbacks = RecordingCallbacks()
    summary = run_batch(options, callbacks)
    assert summary.sent == 1
    assert summary.cancelled
    assert any("Daily send cap" in message for _, message in callbacks.logs)


def test_run_batch_passes_cover_style(tmp_path, fake_pipeline):
    run_batch(make_options(tmp_path, cover_tone="friendly", cover_length="short"))
    call = fake_pipeline["evaluate_calls"][0]
    assert call["tone"] == "friendly"
    assert call["length"] == "short"


def test_run_batch_reuses_llm_cache(tmp_path, fake_pipeline, monkeypatch):
    from src.db import init_db as real_init_db

    monkeypatch.setattr(batch, "init_db", real_init_db)
    calls = []

    def counting_evaluate(resume_text, job, model=None, tone=None, length=None):
        calls.append(job["hr_email"])
        return {
            "applicant_name": "Jane",
            "fit_score": 90,
            "matched_skills": [],
            "subject": "S",
            "body": "B",
        }

    monkeypatch.setattr(batch, "evaluate_job", counting_evaluate)
    options = make_options(tmp_path)
    first = run_batch(options)
    second = run_batch(options)
    assert first.dry_run == 1
    assert second.dry_run == 1
    assert calls == ["hr@acme.test"]


def test_run_batch_parallel_evaluation(tmp_path, fake_pipeline, monkeypatch):
    import threading
    import time

    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def slow_evaluate(resume_text, job, model=None, tone=None, length=None):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        time.sleep(0.05)
        with lock:
            state["active"] -= 1
        return {
            "applicant_name": "Jane",
            "fit_score": 90,
            "matched_skills": [],
            "subject": "S",
            "body": "B",
        }

    monkeypatch.setattr(batch, "evaluate_job", slow_evaluate)
    options = make_options(tmp_path, evaluate_workers=3)
    Path(options.csv_path).write_text(
        CSV_HEADER + "A,Dev,a@x.test,D1\nB,Dev,b@x.test,D2\nC,Dev,c@x.test,D3\n",
        encoding="utf-8",
    )
    callbacks = RecordingCallbacks()
    summary = run_batch(options, callbacks)
    assert summary.evaluated == 3
    assert state["peak"] > 1
    # Results are still consumed in CSV order.
    assert [outcome.job["company"] for outcome in callbacks.outcomes] == ["A", "B", "C"]


def test_run_batch_sequential_by_default(tmp_path, fake_pipeline, monkeypatch):
    import threading
    import time

    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def slow_evaluate(resume_text, job, model=None, tone=None, length=None):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        time.sleep(0.02)
        with lock:
            state["active"] -= 1
        return {
            "applicant_name": "Jane",
            "fit_score": 90,
            "matched_skills": [],
            "subject": "S",
            "body": "B",
        }

    monkeypatch.setattr(batch, "evaluate_job", slow_evaluate)
    options = make_options(tmp_path)
    Path(options.csv_path).write_text(
        CSV_HEADER + "A,Dev,a@x.test,D1\nB,Dev,b@x.test,D2\n",
        encoding="utf-8",
    )
    run_batch(options)
    assert state["peak"] == 1


def test_run_batch_skips_suppressed(tmp_path, fake_pipeline, monkeypatch):
    from src.db import add_suppressed
    from src.db import init_db as real_init_db

    monkeypatch.setattr(batch, "init_db", real_init_db)
    conn = real_init_db(str(tmp_path / "applications.db"))
    add_suppressed(conn, "hr@acme.test", "blocked")
    conn.close()

    calls = []
    monkeypatch.setattr(
        batch,
        "evaluate_job",
        lambda *args, **kwargs: calls.append(1)
        or {
            "applicant_name": "Jane",
            "fit_score": 90,
            "matched_skills": [],
            "subject": "S",
            "body": "B",
        },
    )
    callbacks = RecordingCallbacks()
    summary = run_batch(make_options(tmp_path), callbacks)
    assert summary.skipped == 1
    assert callbacks.outcomes[0].error == "Suppressed recipient"
    assert calls == []


def test_run_batch_interactive_skip_and_quit(tmp_path, fake_pipeline):
    callbacks = RecordingCallbacks()
    callbacks.decisions = ["skip"]
    summary = run_batch(make_options(tmp_path, interactive=True), callbacks)
    assert summary.skipped == 1
    assert fake_pipeline["logged"][0]["status"] == "skipped"

    callbacks = RecordingCallbacks()
    callbacks.decisions = ["quit"]
    summary = run_batch(make_options(tmp_path, interactive=True), callbacks)
    assert summary.cancelled
    assert callbacks.outcomes[0].status == "quit"


def test_run_batch_cancelled_before_start(tmp_path, fake_pipeline):
    cancel = Event()
    cancel.set()
    summary = run_batch(make_options(tmp_path), cancel=cancel)
    assert summary.cancelled
    assert summary.evaluated == 0


def test_run_batch_invalid_min_score(tmp_path, fake_pipeline):
    with pytest.raises(ValueError):
        run_batch(make_options(tmp_path, min_score=0))


def test_run_batch_empty_csv(tmp_path, fake_pipeline):
    options = make_options(tmp_path)
    Path(options.csv_path).write_text(CSV_HEADER, encoding="utf-8")
    callbacks = RecordingCallbacks()
    summary = run_batch(options, callbacks)
    assert summary.evaluated == 0
    assert any("No jobs found" in message for _, message in callbacks.logs)
