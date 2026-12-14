"""CLI entrypoint for job-apply-bot."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from src.batch import BatchCallbacks, RunOptions, run_batch
from src.llm_matcher import (
    DEFAULT_LENGTH,
    DEFAULT_TONE,
    LENGTH_CHOICES,
    RECOMMENDED_MODEL,
    TONE_CHOICES,
)
from src.resume_parser import OCRDependencyError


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
        default=None,
        help=(
            "Gemini model name "
            f"(default: GEMINI_MODEL env var or {RECOMMENDED_MODEL})"
        ),
    )
    parser.add_argument(
        "--gmail-api",
        action="store_true",
        help="Send via the Gmail API (OAuth2 token) instead of SMTP.",
    )
    parser.add_argument(
        "--gmail-token",
        default=os.environ.get("GMAIL_TOKEN_PATH"),
        help="Path to the Gmail API OAuth token JSON (default: GMAIL_TOKEN_PATH).",
    )
    parser.add_argument(
        "--send-delay",
        type=float,
        default=0.0,
        help="Seconds to wait between sends (default: 0).",
    )
    parser.add_argument(
        "--max-sends-per-day",
        type=int,
        default=0,
        help="Stop sending after this many emails today (default: 0 = unlimited).",
    )
    parser.add_argument(
        "--evaluate-workers",
        type=int,
        default=1,
        help="Concurrent Gemini evaluations, 1-5 (default: 1 = sequential).",
    )
    parser.add_argument(
        "--tone",
        choices=list(TONE_CHOICES),
        default=None,
        help=f"Cover-letter tone (default: {DEFAULT_TONE}).",
    )
    parser.add_argument(
        "--length",
        choices=list(LENGTH_CHOICES),
        default=None,
        help=f"Cover-letter length (default: {DEFAULT_LENGTH}).",
    )
    return parser.parse_args(argv)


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


class _CliCallbacks(BatchCallbacks):
    """Console rendering of pipeline events."""

    def log(self, message: str, level: str = "info") -> None:
        stream = sys.stderr if level == "error" else sys.stdout
        print(message, file=stream)

    def evaluated(self, job: dict[str, str], result: dict) -> None:
        _print_draft(job, result)

    def decide(self, job: dict[str, str], result: dict) -> str:
        return {"s": "send", "k": "skip", "q": "quit"}[_prompt_action()]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        # dotenv is optional at runtime if env vars are already set
        pass

    if not (1 <= args.min_score <= 100):
        print("Error: --min-score must be between 1 and 100.", file=sys.stderr)
        return 2

    sender_email = (os.environ.get("GMAIL_ADDRESS") or "").strip()
    app_password = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
    if args.send:
        if args.gmail_api:
            if not sender_email:
                print(
                    "Error: --gmail-api requires GMAIL_ADDRESS for the From header.",
                    file=sys.stderr,
                )
                return 2
            if not args.gmail_token:
                print(
                    "Error: --gmail-api requires --gmail-token (or GMAIL_TOKEN_PATH). "
                    "Connect Gmail in the desktop app first.",
                    file=sys.stderr,
                )
                return 2
        elif not sender_email or not app_password:
            print(
                "Error: --send requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD in environment/.env.",
                file=sys.stderr,
            )
            return 2

    options = RunOptions(
        resume_path=str(Path(args.resume)),
        csv_path=str(Path(args.csv)),
        db_path=str(Path(args.db)),
        min_score=args.min_score,
        send=args.send,
        interactive=args.interactive,
        force_ocr=args.force_ocr,
        model=args.model,
        delivery="gmail_api" if args.gmail_api else "smtp",
        gmail_token_path=args.gmail_token,
        send_delay=max(0.0, float(args.send_delay)),
        max_sends_per_day=max(0, int(args.max_sends_per_day)),
        evaluate_workers=max(1, min(5, int(args.evaluate_workers))),
        cover_tone=args.tone or DEFAULT_TONE,
        cover_length=args.length or DEFAULT_LENGTH,
    )

    try:
        summary = run_batch(options, _CliCallbacks())
    except (FileNotFoundError, OCRDependencyError, RuntimeError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    print("\nSummary:")
    print(f"  evaluated: {summary.evaluated}")
    print(f"  sent:      {summary.sent}")
    print(f"  dry_run:   {summary.dry_run}")
    print(f"  skipped:   {summary.skipped}")
    if summary.cancelled:
        print("  stopped:   yes")
    print(f"  db:        {options.db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
