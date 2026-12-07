# Job-Apply-Bot Design

## Intent
Build a modular Python CLI (`job-apply-bot`) that evaluates job postings against a resume, drafts tailored cover emails, optionally sends them with the resume attached, and tracks outcomes in SQLite. All applicant identity/content is extracted dynamically from the provided resume PDF at runtime (no hardcoded profile data).

## Goals
- Dynamic resume extraction from `--resume` (default `data/resume.pdf`) with no hardcoded applicant details.
- Multi-tier PDF parsing (`pypdf` -> `pdfplumber` -> Tesseract OCR) with SHA-256 cache in SQLite.
- Gemini (`gemini-2.5-flash`) JSON output: `applicant_name`, `fit_score`, `matched_skills`, `subject`, `body`.
- Deduped application tracking in SQLite; skip emails already marked `sent`.
- Gmail SMTP_SSL sending with dynamic sender display name and sanitized attachment filename.
- CLI batch workflow with dry-run default, score threshold, interactive approval, optional forced OCR.

## Non-goals / Anti-goals
- No hardcoded applicant profile, skills, projects, or contact info in code/prompts.
- No invented experience in generated emails.
- No automatic sending without `--send` (dry-run is default).

## Constraints
- Python CLI, Windows-friendly.
- Project root is this repository directory; structure created directly here.
- Dependencies: `google-genai`, `pypdf`, `pdfplumber`, `pytesseract`, `pdf2image`, `pillow`, `python-dotenv`.
- OCR fallback must fail gracefully with clear message when Tesseract/Poppler are missing.
- Resume cache keyed by SHA-256 of PDF bytes; bypassed only when `--force-ocr` is used.

## Approach (approved)
Single-process modular CLI with clear module boundaries:
- `src/db.py`: owns SQLite schema/init and data access (`applications`, `resume_cache`), dedupe checks, status logging.
- `src/resume_parser.py`: computes SHA-256, reads/writes cache via `db`, performs tiered extraction per page with min-char threshold, renders pages via `pdf2image`+`pytesseract` only when needed, returns text + extraction method.
- `src/llm_matcher.py`: builds prompt from extracted resume text + job row only; calls `google-genai` (`gemini-2.5-flash`) with `response_mime_type="application/json"`; validates/parses required JSON fields.
- `src/mailer.py`: builds MIME message, attaches resume as `<Applicant_Name>_Resume.pdf` (sanitized), sends via `smtplib.SMTP_SSL('smtp.gmail.com', 465)` using `.env` creds.
- `main.py`: argparse CLI (`--resume`, `--csv`, `--min-score`, `--send`, `--interactive`, `--force-ocr`), loads `.env`, orchestrates parse->match->gate->confirm->send/log flow.

Alternatives considered (not chosen): monolithic single script (harder to test/maintain) and async/pipeline architecture (unnecessary for small batch CLI). The approved modular approach matches the requested structure and keeps responsibilities testable.

## Design details
- **DB schema**
  - `applications(id INTEGER PK, company TEXT, role TEXT, recipient_email TEXT UNIQUE, fit_score INTEGER, subject TEXT, body TEXT, status TEXT, applied_at TEXT)`
  - `resume_cache(file_hash TEXT PK, extracted_text TEXT, extraction_method TEXT, updated_at TEXT)`
- **Deduping:** before processing/sending, skip rows whose `recipient_email` is already recorded as `sent`.
- **Parser:** per-page text collection; tier chosen by first successful method meeting threshold (or per-page fallback with overall method recorded as highest tier used; log per-run tier). `--force-ocr` skips cache and uses OCR path.
- **LLM prompt/contract:** instruct model to use only resume text; never invent experience; include contact/links found in resume in sign-off; return strict JSON fields. Clamp/validate `fit_score` to 1-100 int.
- **Mailer:** sender header `f"{applicant_name} <{GMAIL_ADDRESS}>"`; attachment filename derived from applicant name (`John_Carlo_B_Namor_Resume.pdf` style) with safe fallback.
- **CLI flow:** load CSV rows -> for each row: dedupe check -> (if needed) parse resume once/cached -> LLM match -> print summary -> if score < min_score mark/skip -> dry-run logs `dry_run` unless `--send`; interactive prompts `[s]end/[k]ip/[q]uit`; on send success log `sent` with timestamp.
- **Samples/tests:** `data/jobs.csv` includes one backend/automation match and one Senior iOS Swift mismatch. Smoke tests verify cache table behavior, parser fallback selection/missing-OCR handling, and `python main.py --help`.

## Risks / notes
- Real Gemini/Gmail credentials required for live send; dry-run works without sending.
- OCR depends on local Tesseract/Poppler binaries; code must report missing dependencies clearly.
- LLM output must be JSON-validated defensively before use.
