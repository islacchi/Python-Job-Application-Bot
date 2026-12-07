# job-apply-bot

A modular Python CLI that automates job application evaluation, cover letter drafting, email sending, and application tracking.

## Core rule: dynamic resume extraction (no hardcoded profile data)

The bot does **not** hardcode applicant name, contact details, skills, or projects. At runtime it extracts text from the resume PDF you provide (`--resume`, default `data/resume.pdf`) and feeds that extracted text to the LLM.

## Project structure

```text
job-apply-bot/
├── data/
│   ├── jobs.csv              # Input queue (company, role, hr_email, job_description)
│   └── applications.db       # Auto-created SQLite database
├── src/
│   ├── __init__.py
│   ├── db.py                 # SQLite init, dedupe checks, logging, resume cache
│   ├── resume_parser.py      # Multi-tier PDF extractor + SHA-256 cache
│   ├── llm_matcher.py        # Gemini matcher (dynamic JSON output)
│   └── mailer.py             # Gmail SMTP_SSL sender with PDF attachment
├── main.py                   # CLI entrypoint
├── .env.example
├── requirements.txt
└── README.md
```

## Setup

### 1. Python environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Environment variables

Copy `.env.example` to `.env` and fill in values:

```env
GEMINI_API_KEY=your_gemini_api_key_here
GMAIL_ADDRESS=you@gmail.com
GMAIL_APP_PASSWORD=your_gmail_app_password_here
```

Notes:
- `GMAIL_APP_PASSWORD` must be a Gmail **App Password** (not your normal password). Google Account 2-Step Verification is required.
- Never commit `.env`.

### 3. System dependencies for OCR fallback (Tesseract + Poppler)

The resume parser uses a 3-tier fallback:
1. `pypdf`
2. `pdfplumber` (if extracted text is too small)
3. Tesseract OCR via `pdf2image` + `pytesseract` (for scanned/image PDFs)

OCR fallback requires native binaries:

- **Tesseract OCR**
  - Windows: install from UB Mannheim build or `winget install UB-Mannheim.TesseractOCR`
  - Ensure `tesseract.exe` is on PATH (or configure pytesseract path)
- **Poppler** (needed by `pdf2image` to render PDF pages)
  - Windows: install Poppler and add its `bin` folder to PATH
  - Alternatively set `POPPLER_PATH` env var to the Poppler `bin` directory

If OCR is triggered but Tesseract/Poppler are missing, the app exits with a clear error message explaining what to install.

## Usage

Dry run (default, no email sent):

```powershell
python main.py --resume data/resume.pdf --csv data/jobs.csv --min-score 70
```

Interactive review (prompt per qualifying job):

```powershell
python main.py --interactive
```

Actually send emails (after review/gating):

```powershell
python main.py --send --interactive
```

Force OCR extraction (bypass resume cache):

```powershell
python main.py --force-ocr
```

### CLI options

- `--resume <path>`: resume PDF path (default: `data/resume.pdf`)
- `--csv <path>`: jobs CSV path (default: `data/jobs.csv`)
- `--min-score <int>`: minimum fit score to qualify (default: `70`)
- `--send`: actually send emails (default is dry-run)
- `--interactive`: prompt `[s]end / [k]ip / [q]uit` for each qualifying draft
- `--force-ocr`: bypass cache and force OCR extraction

## Data & behavior

- `data/applications.db` is created automatically.
- `resume_cache` table caches extracted resume text by SHA-256 hash of the PDF (avoids repeated OCR).
- `applications` table logs each processed application (`dry_run`, `sent`, `skipped`) and dedupes by `recipient_email` (skips emails already marked `sent`).
- The LLM is instructed to use only extracted resume content and never invent experience.

## Smoke tests

Run unit/smoke tests:

```powershell
python -m unittest discover -s tests -v
```

Quick CLI check:

```powershell
python main.py --help
```
