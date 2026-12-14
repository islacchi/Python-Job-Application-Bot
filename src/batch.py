"""Reusable batch pipeline shared by the CLI and the desktop UI.

``run_batch`` evaluates jobs from a CSV against a resume, drafts tailored
emails, optionally sends them, and logs every processed application to the
pipeline SQLite database. Callers customize behavior through ``BatchCallbacks``
(console output for the CLI, Qt signals for the desktop app).
"""

from __future__ import annotations

import csv
import io
import json
import os
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from src.db import (
    count_sent_since,
    get_llm_cache,
    init_db,
    is_already_sent,
    is_suppressed,
    local_day_start_iso,
    log_application,
    prune_llm_cache,
    put_llm_cache,
)
from src.errors import classify_exception
from src.fsutil import atomic_write_text
from src.llm_matcher import (
    DEFAULT_LENGTH,
    DEFAULT_TONE,
    cache_key,
    evaluate_job,
    resolve_model,
    validate_match_result,
)
from src.mailer import send_email
from src.resume_parser import extract_text_from_pdf

REQUIRED_COLUMNS = {"company", "role", "hr_email", "job_description"}


@dataclass
class RunOptions:
    resume_path: str
    csv_path: str
    db_path: str
    min_score: int = 70
    send: bool = False
    interactive: bool = False
    force_ocr: bool = False
    model: str | None = None
    delivery: str = "smtp"  # "smtp" or "gmail_api"
    gmail_token_path: str | None = None
    send_delay: float = 0.0
    max_sends_per_day: int = 0  # 0 = unlimited
    evaluate_workers: int = 1  # concurrent Gemini evaluations (1 = sequential)
    cover_tone: str = DEFAULT_TONE
    cover_length: str = DEFAULT_LENGTH


@dataclass
class RunSummary:
    evaluated: int = 0
    sent: int = 0
    dry_run: int = 0
    skipped: int = 0
    cancelled: bool = False
    error: str | None = None


@dataclass
class JobOutcome:
    """Result of processing a single job row."""

    job: dict[str, str]
    status: str  # sent | dry_run | skipped | error | quit
    result: dict[str, Any] | None = None
    error: str | None = None
    category: str | None = None

    @property
    def score(self) -> int | None:
        if self.result is None:
            return None
        try:
            value = self.result.get("fit_score")
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None


@dataclass
class _PreparedJob:
    """A job row prepared (or being evaluated) in the ordered pipeline."""

    job: dict[str, str]
    recipient: str = ""
    label: str = ""
    result: dict[str, Any] | None = None
    error: Exception | None = None
    already_sent: bool = False
    suppressed: bool = False
    from_cache: bool = False
    cache_key: str | None = None


class BatchCallbacks:
    """No-op callback base class; override what you need."""

    def log(self, message: str, level: str = "info") -> None:  # noqa: B027 - intentional no-op
        pass

    def progress(self, index: int, total: int) -> None:  # noqa: B027
        pass

    def evaluated(self, job: dict[str, str], result: dict[str, Any]) -> None:  # noqa: B027
        pass

    def decide(self, job: dict[str, str], result: dict[str, Any]) -> str:
        """Return ``send``, ``skip`` or ``quit`` for a qualifying draft."""
        return "send"

    def outcome(self, outcome: JobOutcome) -> None:  # noqa: B027
        pass


def load_jobs(csv_path: str | Path) -> list[dict[str, str]]:
    """Load and validate job rows from a CSV file."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"Jobs CSV not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = set(reader.fieldnames or [])
        missing = REQUIRED_COLUMNS - fieldnames
        if missing:
            raise ValueError(
                f"Jobs CSV is missing required columns: {sorted(missing)}. "
                f"Found columns: {reader.fieldnames}"
            )
        rows = []
        for i, row in enumerate(reader, start=2):
            cleaned = {k: (v or "").strip() for k, v in row.items() if k is not None}
            if not any(cleaned.values()):
                continue
            for col in REQUIRED_COLUMNS:
                if not cleaned.get(col):
                    raise ValueError(f"Missing '{col}' in CSV row {i}: {cleaned}")
            rows.append(cleaned)
        return rows


def save_jobs(csv_path: str | Path, jobs: list[dict[str, str]]) -> None:
    """Write job rows back to a CSV file atomically."""
    path = Path(csv_path)
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["company", "role", "hr_email", "job_description"],
        extrasaction="ignore",
    )
    writer.writeheader()
    for job in jobs:
        writer.writerow({key: job.get(key, "") for key in writer.fieldnames})
    atomic_write_text(path, buffer.getvalue())


def _notify(callbacks: BatchCallbacks, method: str, *args: Any) -> Any:
    handler = getattr(callbacks, method, None)
    if handler is None:
        return None
    return handler(*args)


def _throttle_wait(cancel: Event, seconds: float) -> None:
    """Sleep between sends while staying responsive to cancellation."""
    if seconds > 0:
        cancel.wait(seconds)


def run_batch(
    options: RunOptions,
    callbacks: BatchCallbacks | None = None,
    cancel: Event | None = None,
) -> RunSummary:
    """Run the evaluation/send pipeline.

    Raises resume-extraction errors (FileNotFoundError, OCRDependencyError,
    RuntimeError, ValueError) so callers can present them to the user.
    Per-job LLM or mail errors are reported through ``JobOutcome`` and do not
    abort the batch.
    """
    callbacks = callbacks or BatchCallbacks()
    cancel = cancel or Event()
    summary = RunSummary()

    jobs = load_jobs(options.csv_path)
    if not jobs:
        _notify(callbacks, "log", "No jobs found in CSV.")
        return summary

    if not (1 <= options.min_score <= 100):
        raise ValueError("min_score must be between 1 and 100.")

    conn = init_db(options.db_path)
    try:
        _notify(callbacks, "log", "Extracting resume text...")
        resume_text, extraction_method = extract_text_from_pdf(
            options.resume_path,
            conn=conn,
            force_ocr=options.force_ocr,
        )
        _notify(callbacks, "log", f"Resume extraction method: {extraction_method}")
        _notify(callbacks, "log", f"Loaded {len(jobs)} job(s) from {options.csv_path}")
        _notify(
            callbacks,
            "log",
            f"Mode: {'SEND' if options.send else 'DRY-RUN'} | min_score={options.min_score}"
            f" | delivery={options.delivery}"
            f" | interactive={options.interactive}"
            f" | model={resolve_model(options.model)}",
        )

        total = len(jobs)
        model_name = resolve_model(options.model)
        try:
            prune_llm_cache(conn)
        except Exception:  # noqa: BLE001 - cache maintenance is best effort
            pass
        workers = max(1, min(5, int(options.evaluate_workers or 1)))

        def _prepare(index: int) -> _PreparedJob:
            job = jobs[index]
            recipient = job["hr_email"].strip().lower()
            prepared = _PreparedJob(
                job=job,
                recipient=recipient,
                label=f"{job['company']} / {job['role']} <{recipient}>",
            )
            if is_already_sent(conn, recipient):
                prepared.already_sent = True
                return prepared
            if is_suppressed(conn, recipient):
                prepared.suppressed = True
                return prepared
            prepared.cache_key = cache_key(
                resume_text,
                job,
                model_name,
                options.cover_tone,
                options.cover_length,
            )
            cached = get_llm_cache(conn, prepared.cache_key)
            if cached:
                try:
                    prepared.result = validate_match_result(json.loads(cached))
                    prepared.from_cache = True
                except (ValueError, json.JSONDecodeError):
                    prepared.result = None
                    prepared.from_cache = False
            return prepared

        def _evaluations():
            """Yield prepared jobs in order, evaluating up to ``workers`` ahead."""
            executor = ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="job-eval"
            )
            pending: dict[Future, tuple[int, _PreparedJob]] = {}
            ready: dict[int, _PreparedJob] = {}
            next_submit = 0
            next_yield = 0
            try:
                while next_yield < total:
                    if cancel.is_set():
                        summary.cancelled = True
                        return
                    while (
                        next_submit < total
                        and len(pending) < workers
                        and not cancel.is_set()
                    ):
                        prepared = _prepare(next_submit)
                        if prepared.already_sent or prepared.suppressed or prepared.result is not None:
                            ready[next_submit] = prepared
                        else:
                            future = executor.submit(
                                evaluate_job,
                                resume_text,
                                jobs[next_submit],
                                model=options.model,
                                tone=options.cover_tone,
                                length=options.cover_length,
                            )
                            pending[future] = (next_submit, prepared)
                        next_submit += 1

                    if next_yield in ready:
                        yield ready.pop(next_yield)
                        next_yield += 1
                        continue

                    entry = next(
                        (
                            (future, data)
                            for future, data in pending.items()
                            if data[0] == next_yield
                        ),
                        None,
                    )
                    if entry is None:
                        return
                    future, (_, prepared) = entry
                    try:
                        prepared.result = future.result()
                    except Exception as exc:  # noqa: BLE001 - reported per job
                        prepared.error = exc
                    pending.pop(future)
                    yield prepared
                    next_yield += 1
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

        for position, prepared in enumerate(_evaluations(), start=1):
            _notify(callbacks, "progress", position - 1, total)
            if cancel.is_set():
                summary.cancelled = True
                break

            job = prepared.job
            recipient = prepared.recipient
            company = job["company"]
            role = job["role"]
            label = prepared.label

            if prepared.already_sent:
                _notify(callbacks, "log", f"[skip] Already sent: {label}")
                summary.skipped += 1
                _notify(
                    callbacks,
                    "outcome",
                    JobOutcome(job=job, status="skipped", error="Already sent"),
                )
                continue

            if prepared.suppressed:
                _notify(callbacks, "log", f"[skip] Suppressed recipient: {label}")
                summary.skipped += 1
                _notify(
                    callbacks,
                    "outcome",
                    JobOutcome(job=job, status="skipped", error="Suppressed recipient"),
                )
                continue

            if prepared.error is not None:
                category = classify_exception(prepared.error)
                message = f"LLM evaluation failed for {label}: {prepared.error}"
                _notify(callbacks, "log", f"[error:{category}] {message}", "error")
                summary.skipped += 1
                _notify(
                    callbacks,
                    "outcome",
                    JobOutcome(job=job, status="error", error=message, category=category),
                )
                continue

            result = prepared.result
            if result is None:  # pragma: no cover - defensive
                continue
            if prepared.from_cache:
                _notify(callbacks, "log", f"[cache] Reusing evaluation for {label}")
            elif prepared.cache_key:
                try:
                    put_llm_cache(conn, prepared.cache_key, json.dumps(result))
                except Exception as exc:  # noqa: BLE001 - caching is best effort
                    _notify(
                        callbacks,
                        "log",
                        f"[warning:{classify_exception(exc)}] Could not cache evaluation: {exc}",
                        "warning",
                    )

            summary.evaluated += 1
            _notify(callbacks, "evaluated", job, result)

            score = int(result["fit_score"])
            if score < options.min_score:
                _notify(
                    callbacks,
                    "log",
                    f"[skip] Fit score {score} < min-score {options.min_score}; not sending.",
                )
                summary.skipped += 1
                _notify(callbacks, "outcome", JobOutcome(job=job, status="skipped", result=result))
                continue

            if cancel.is_set():
                summary.cancelled = True
                break

            action = "send"
            if options.interactive:
                action = (_notify(callbacks, "decide", job, result) or "skip").lower()

            if action == "quit":
                _notify(callbacks, "log", "[quit] Stopping at user request.")
                summary.cancelled = True
                _notify(callbacks, "outcome", JobOutcome(job=job, status="quit", result=result))
                break
            if action == "skip":
                _notify(callbacks, "log", f"[skip] Skipped by user: {label}")
                try:
                    log_application(
                        conn,
                        company=company,
                        role=role,
                        recipient_email=recipient,
                        fit_score=score,
                        subject=result["subject"],
                        body=result["body"],
                        status="skipped",
                    )
                except Exception as exc:  # noqa: BLE001 - logging must not abort the batch
                    _notify(
                        callbacks,
                        "log",
                        f"[warning:{classify_exception(exc)}] Could not log skipped job "
                        f"{label}: {exc}",
                        "warning",
                    )
                summary.skipped += 1
                _notify(callbacks, "outcome", JobOutcome(job=job, status="skipped", result=result))
                continue

            if options.send:
                try:
                    if options.max_sends_per_day > 0:
                        sent_today = count_sent_since(conn, local_day_start_iso())
                        if sent_today >= options.max_sends_per_day:
                            _notify(
                                callbacks,
                                "log",
                                f"[cap] Daily send cap reached "
                                f"({options.max_sends_per_day}); stopping.",
                                "warning",
                            )
                            summary.cancelled = True
                            break
                    if summary.sent > 0:
                        _throttle_wait(cancel, options.send_delay)
                        if cancel.is_set():
                            summary.cancelled = True
                            break
                    sender = (os.environ.get("GMAIL_ADDRESS") or "").strip()
                    if options.delivery == "gmail_api":
                        from src.gmail_api import (
                            GmailAPIError,
                            load_credentials,
                            send_application,
                        )

                        if not sender:
                            raise ValueError(
                                "Missing GMAIL_ADDRESS for the From header of Gmail API sends."
                            )
                        credentials = load_credentials(options.gmail_token_path or "")
                        if credentials is None:
                            raise GmailAPIError(
                                "Gmail API is not connected. Open Settings → Gmail API "
                                "and click Connect Gmail."
                            )
                        send_application(
                            credentials,
                            sender_email=sender,
                            applicant_name=result["applicant_name"],
                            recipient_email=recipient,
                            subject=result["subject"],
                            body=result["body"],
                            resume_path=options.resume_path,
                        )
                    else:
                        password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
                        if not sender or not password:
                            raise ValueError(
                                "Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD for sending."
                            )
                        send_email(
                            sender_email=sender,
                            app_password=password,
                            applicant_name=result["applicant_name"],
                            recipient_email=recipient,
                            subject=result["subject"],
                            body=result["body"],
                            resume_path=options.resume_path,
                        )
                except Exception as exc:  # noqa: BLE001
                    category = classify_exception(exc)
                    message = f"Failed to send to {recipient}: {exc}"
                    _notify(callbacks, "log", f"[error:{category}] {message}", "error")
                    summary.skipped += 1
                    _notify(
                        callbacks,
                        "outcome",
                        JobOutcome(
                            job=job,
                            status="error",
                            result=result,
                            error=message,
                            category=category,
                        ),
                    )
                    continue

                # The email is out; a logging problem must not be reported as a
                # send failure (that would invite a duplicate send).
                summary.sent += 1
                _notify(callbacks, "log", f"[sent] Email sent to {recipient}")
                try:
                    log_application(
                        conn,
                        company=company,
                        role=role,
                        recipient_email=recipient,
                        fit_score=score,
                        subject=result["subject"],
                        body=result["body"],
                        status="sent",
                    )
                except Exception as exc:  # noqa: BLE001
                    message = f"Email sent to {recipient} but logging failed: {exc}"
                    _notify(
                        callbacks,
                        "log",
                        f"[warning:{classify_exception(exc)}] {message}",
                        "warning",
                    )
                    _notify(
                        callbacks,
                        "outcome",
                        JobOutcome(
                            job=job,
                            status="sent",
                            result=result,
                            error=message,
                            category=classify_exception(exc),
                        ),
                    )
                else:
                    _notify(
                        callbacks, "outcome", JobOutcome(job=job, status="sent", result=result)
                    )
            else:
                try:
                    log_application(
                        conn,
                        company=company,
                        role=role,
                        recipient_email=recipient,
                        fit_score=score,
                        subject=result["subject"],
                        body=result["body"],
                        status="dry_run",
                    )
                except Exception as exc:  # noqa: BLE001
                    category = classify_exception(exc)
                    message = f"Failed to log dry-run draft for {recipient}: {exc}"
                    _notify(callbacks, "log", f"[error:{category}] {message}", "error")
                    summary.skipped += 1
                    _notify(
                        callbacks,
                        "outcome",
                        JobOutcome(
                            job=job,
                            status="error",
                            result=result,
                            error=message,
                            category=category,
                        ),
                    )
                else:
                    summary.dry_run += 1
                    _notify(
                        callbacks,
                        "log",
                        f"[dry-run] Draft logged (not sent) for {recipient}",
                    )
                    _notify(
                        callbacks,
                        "outcome",
                        JobOutcome(job=job, status="dry_run", result=result),
                    )

        _notify(callbacks, "progress", total, total)
    finally:
        conn.close()

    return summary
