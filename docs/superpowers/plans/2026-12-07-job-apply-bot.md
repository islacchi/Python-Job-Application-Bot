# Job-Apply-Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a modular Python CLI that dynamically parses a resume PDF, scores jobs with Gemini, drafts/sends tailored application emails, and tracks applications in SQLite.

**Architecture:** Single-process modular CLI (`main.py` orchestrator + `src/` modules). SQLite stores both application logs and resume extraction cache. Resume parsing is tiered (`pypdf` -> `pdfplumber` -> Tesseract OCR) and cached by SHA-256.

**Tech Stack:** Python 3, sqlite3, argparse, google-genai, pypdf, pdfplumber, pytesseract, pdf2image, pillow, python-dotenv, smtplib/email stdlib.

**Spec:** `docs/superpowers/specs/2026-12-07-job-apply-bot-design.md`

## Global Constraints

- No hardcoded applicant name/contact/skills/projects; all applicant data comes from extracted resume text at runtime.
- Resume cache keyed by SHA-256 of PDF bytes in `resume_cache`; skip re-extraction unless hash changes or `--force-ocr`.
- 3-tier extraction fallback per page: `pypdf` -> `pdfplumber` -> Tesseract OCR; log tier used.
- OCR missing dependency (Tesseract/Poppler) must produce a clear, graceful error when OCR is triggered.
- LLM uses `gemini-2.5-flash` with `response_mime_type="application/json"` and returns strict JSON (`applicant_name`, `fit_score` 1-100 int, `matched_skills`, `subject`, `body` < 180 words, no invented experience, signed with resume contact/links).
- DB table `applications` includes UNIQUE `recipient_email`; skip rows already marked `sent`.
- Mailer uses `smtplib.SMTP_SSL("smtp.gmail.com", 465)`, dynamic sender name, sanitized attachment filename based on applicant name.
- CLI defaults: `--resume data/resume.pdf`, `--csv data/jobs.csv`, `--min-score 70`, dry-run unless `--send`; supports `--interactive` and `--force-ocr`.

## Review Focus

- Scanned/image-only PDF (pypdf/pdfplumber return near-empty): should fall back to OCR or give clear missing-dependency message.
- Re-running same resume should hit `resume_cache` (no re-OCR) unless `--force-ocr`.
- Recipient already marked `sent` in DB: must be skipped (no LLM/send/log-duplication side effect).
- LLM returns malformed/non-JSON or out-of-range score: should fail safely with clear error/validation.
- Missing `.env`/SMTP/Gemini creds during `--send`: should error clearly; dry-run should still work without SMTP send.

---

### Task 1: Project scaffold & dependencies

**Files:**
- Create: `src/__init__.py`, `data/jobs.csv`, `.env.example`, `requirements.txt`, `README.md`, `.gitignore`

- [ ] **Step 1: Create package/data scaffold** (dirs `src`, `data`).
- [ ] **Step 2: Write `.env.example`** with `GEMINI_API_KEY=`, `GMAIL_ADDRESS=`, `GMAIL_APP_PASSWORD=`.
- [ ] **Step 3: Write `requirements.txt`** with required packages.
- [ ] **Step 4: Write `data/jobs.csv`** with 2 sample rows (backend/automation fit, Senior iOS Swift mismatch).
- [ ] **Step 5: Write `README.md`** with setup, Tesseract/Poppler notes, and usage examples.
- [ ] **Step 6: Add `.gitignore`** for `.venv/`, `__pycache__/`, `.env`, `data/applications.db`, `*.pyc`.

### Task 2: Database layer (`src/db.py`)

**Files:**
- Create: `src/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces: `init_db(db_path)`, `get_connection(db_path)`, `get_cached_resume(conn, file_hash)`, `upsert_resume_cache(conn, file_hash, text, method)`, `is_already_sent(conn, email)`, `log_application(conn, **fields)`.

- [ ] **Step 1: Write failing tests** for table creation (`applications`, `resume_cache`), cache upsert/get, and `sent` dedupe.
- [ ] **Step 2: Run tests to confirm fail.**
- [ ] **Step 3: Implement db module** with schema creation and helpers; ISO timestamps.
- [ ] **Step 4: Run tests to pass.**

### Task 3: Multi-tier resume parser (`src/resume_parser.py`)

**Files:**
- Create: `src/resume_parser.py`
- Test: `tests/test_resume_parser.py`

**Interfaces:**
- Produces: `sha256_file(path)`, `extract_text_from_pdf(path, conn=None, force_ocr=False, min_chars=100) -> (text, method)`.

- [ ] **Step 1: Write failing tests** for SHA-256 stability, cache hit bypasses extraction, fallback selection (mocked extractors), and clear OCR-missing error.
- [ ] **Step 2: Run tests to confirm fail.**
- [ ] **Step 3: Implement parser** with per-page tier fallback (`pypdf`/`pdfplumber`/`tesseract_ocr`), cache read/write, method logging, graceful missing-binary handling.
- [ ] **Step 4: Run tests to pass.**

### Task 4: LLM matcher (`src/llm_matcher.py`)

**Files:**
- Create: `src/llm_matcher.py`
- Test: `tests/test_llm_matcher.py`

**Interfaces:**
- Produces: `evaluate_job(resume_text, job: dict, api_key=None) -> dict` returning validated JSON fields.

- [ ] **Step 1: Write failing tests** for JSON validation/score clamping/required keys (mock client).
- [ ] **Step 2: Run tests to confirm fail.**
- [ ] **Step 3: Implement matcher** using `google-genai` client, `gemini-2.5-flash`, JSON response mime type, strict prompt grounded in resume text only.
- [ ] **Step 4: Run tests to pass.**

### Task 5: Mailer (`src/mailer.py`)

**Files:**
- Create: `src/mailer.py`
- Test: `tests/test_mailer.py`

**Interfaces:**
- Produces: `sanitize_filename(name)`, `build_message(...)`, `send_email(...)`.

- [ ] **Step 1: Write failing tests** for filename sanitization, sender/attachment headers, and send invocation (mock SMTP).
- [ ] **Step 2: Run tests to confirm fail.**
- [ ] **Step 3: Implement mailer** with `SMTP_SSL` port 465, env creds, PDF attachment.
- [ ] **Step 4: Run tests to pass.**

### Task 6: CLI orchestration (`main.py`)

**Files:**
- Create: `main.py`
- Test: smoke via `python main.py --help` and unit tests above

- [ ] **Step 1: Implement argparse CLI** with required flags/defaults.
- [ ] **Step 2: Implement batch flow**: load env/DB/CSV, extract resume once (cached), per-row dedupe->match->score gate->dry-run/interactive/send->log.
- [ ] **Step 3: Wire interactive prompt** `[s]end / [k]ip / [q]uit`.
- [ ] **Step 4: Ensure clear console output** (extraction tier, score, action, status).

### Task 7: Verification

- [ ] **Step 1: Run `python -m unittest discover -s tests -v`.**
- [ ] **Step 2: Run `python main.py --help`.**
- [ ] **Step 3: Smoke-check CSV/DB/cache behavior (dry-run) where feasible without real credentials.**
- [ ] **Step 4: Report results and any environment caveats (Tesseract/Poppler/Gemini creds).**
