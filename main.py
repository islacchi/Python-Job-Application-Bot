"""CLI entrypoint for job-apply-bot."""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

from src.db import init_db, is_already_sent, log_application
from src.llm_matcher import evaluate_job
from src.mailer import send_email
from src.resume_parser import OCRDependencyError, extract_text_from_pdf


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="job-apply-bot",
        description="Evaluate jobs against a resume, draft tailored cover emails, and optionally send them.",
    )
    parser.add_argument(
        "--resume",
        default="data/resume.pdf",
        help="Path to resume PDF (default: data/resume.pdf)",
    )
    parser.add_argument(
        "--csv",
        default="data/jobs.csv",
        help="Path to jobs CSV (default: data/jobs.csv)",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=70,
        help="Minimum fit score (1-100) required to qualify (default: 70)",
    )
    parser.add_argument(
        "--send",
        action="store_true",
        help="Actually send emails via Gmail SMTP. Default is dry-run (no emails sent).",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Prompt for each qualifying draft: [s]end / [k]ip / [q]uit",
    )
    parser.add_argument(
        "--force-ocr",
        action="store_true",
        help="Bypass resume cache and force Tesseract OCR extraction.",
    )
    parser.add_argument(
        "--db",
        default="data/applications.db",
        help="Path to SQLite database (default: data/applications.db)",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        help="Gemini model name (default: gemini-2.5-flash, or GEMINI_MODEL env var)",
    )
    return parser.parse_args(argv)


def _load_jobs(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Jobs CSV not found: {csv_path}")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"company", "role", "hr_email", "job_description"}
        fieldnames = set(reader.fieldnames or [])
        missing = required - fieldnames
        if missing:
            raise ValueError(
                f"Jobs CSV is missing required columns: {sorted(missing)}. "
                f"Found columns: {reader.fieldnames}"
            )
        rows = []
        for i, row in enumerate(reader, start=2):
            cleaned = {k: (v or "").strip() for k, v in row.items()}
            # skip completely empty lines
            if not any(cleaned.values()):
                continue
            # basic validation
            for col in required:
                if not cleaned.get(col):
                    raise ValueError(f"Missing '{col}' in CSV row {i}: {cleaned}")
            rows.append(cleaned)
        return rows


def _prompt_action() -> str:
    while True:
        choice = input("Action? [s]end / [k]ip / [q]uit: ").strip().lower()
        if choice in {"s", "k", "q"}:
            return choice
        print("Please enter 's', 'k', or 'q'.")


def _print_draft(job: dict[str, str], result: dict) -> None:
    print("\n" + "=" * 72)
    print(f"Company:   {job['company']}")
    print(f"Role:      {job['role']}")
    print(f"Recipient: {job['hr_email']}")
    print(f"Applicant: {result.get('applicant_name', '')}")
    print(f"Fit score: {result.get('fit_score')}")
    skills = result.get("matched_skills") or []
    print(f"Matched:   {', '.join(skills) if skills else '(none)'}")
    print(f"Subject:   {result.get('subject', '')}")
    print("-" * 72)
    print(result.get("body", ""))
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        # dotenv is optional at runtime if env vars are already set
        pass

    resume_path = Path(args.resume)
    csv_path = Path(args.csv)
    db_path = Path(args.db)

    if not (1 <= args.min_score <= 100):
        print("Error: --min-score must be between 1 and 100.", file=sys.stderr)
        return 2

    try:
        jobs = _load_jobs(csv_path)
    except Exception as e:
        print(f"Error loading jobs CSV: {e}", file=sys.stderr)
        return 2

    if not jobs:
        print("No jobs found in CSV.")
        return 0

    conn = init_db(str(db_path))

    # Extract resume once (cached unless --force-ocr)
    try:
        resume_text, extraction_method = extract_text_from_pdf(
            str(resume_path),
            conn=conn,
            force_ocr=args.force_ocr,
        )
    except (FileNotFoundError, OCRDependencyError, RuntimeError, ValueError) as e:
        print(f"Error extracting resume: {e}", file=sys.stderr)
        return 2

    print(f"[main] Resume extraction method used: {extraction_method}")
    print(f"[main] Loaded {len(jobs)} job(s) from {csv_path}")
    print(f"[main] Mode: {'SEND' if args.send else 'DRY-RUN'} | min_score={args.min_score} | interactive={args.interactive} | model={args.model}")

    sender_email = (os.environ.get("GMAIL_ADDRESS") or "").strip()
    app_password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
    if args.send and (not sender_email or not app_password):
        print(
            "Error: --send requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD in environment/.env.",
            file=sys.stderr,
        )
        return 2

    processed = 0
    sent = 0
    dry_runs = 0
    skipped = 0

    for job in jobs:
        recipient = job["hr_email"].strip().lower()
        company = job["company"]
        role = job["role"]

        if is_already_sent(conn, recipient):
            print(f"[skip] Already sent: {company} / {role} <{recipient}>")
            skipped += 1
            continue

        print(f"\n[eval] Evaluating: {company} / {role} <{recipient}>")
        try:
            result = evaluate_job(resume_text, job, model=args.model)
        except Exception as e:
            print(f"[error] LLM evaluation failed for {company} / {role}: {e}", file=sys.stderr)
            skipped += 1
            continue

        _print_draft(job, result)
        processed += 1

        score = int(result["fit_score"])
        if score < args.min_score:
            print(f"[skip] Fit score {score} < min-score {args.min_score}; not sending.")
            skipped += 1
            continue

        action = "s"
        if args.interactive:
            action = _prompt_action()

        if action == "q":
            print("[quit] Stopping at user request.")
            break
        if action == "k":
            print(f"[skip] Skipped by user: {company} / {role}")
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
            skipped += 1
            continue

        # action == 's'
        if args.send:
            try:
                # Re-read creds in case loaded from .env only
                sender = (os.environ.get("GMAIL_ADDRESS") or "").strip()
                password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
                if not sender or not password:
                    raise ValueError("Missing GMAIL_ADDRESS or GMAIL_APP_PASSWORD for sending.")
                send_email(
                    sender_email=sender,
                    app_password=password,
                    applicant_name=result["applicant_name"],
                    recipient_email=recipient,
                    subject=result["subject"],
                    body=result["body"],
                    resume_path=str(resume_path),
                )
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
                sent += 1
                print(f"[sent] Email sent to {recipient}")
            except Exception as e:
                print(f"[error] Failed to send to {recipient}: {e}", file=sys.stderr)
                skipped += 1
        else:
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
            dry_runs += 1
            print(f"[dry-run] Draft logged (not sent) for {recipient}")

    print("\nSummary:")
    print(f"  evaluated: {processed}")
    print(f"  sent:      {sent}")
    print(f"  dry_run:   {dry_runs}")
    print(f"  skipped:   {skipped}")
    print(f"  db:        {db_path}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
