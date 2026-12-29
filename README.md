# job-apply-bot

`job-apply-bot` is a modular Python application that automates job application evaluation, cover-letter drafting, email sending, and application tracking. It ships with both a **PySide6 desktop UI** and a **CLI**.

It reads a resume PDF, compares it against job rows from a CSV, asks Gemini to score the fit and draft a tailored application email, then (optionally) sends the email with your resume attached via Gmail SMTP. All results are logged in a local SQLite database.

## Key behavior (important)

- **No hardcoded applicant profile data.** The app does **not** hardcode your name, email, phone, skills, or projects.
- Applicant details are **extracted dynamically at runtime** from the resume PDF you pass via `--resume` (default: `data/resume.pdf`).
- The LLM is instructed to use **only** the extracted resume text and to **never invent experience**.
- Default mode is **dry-run** (no emails are sent unless you pass `--send`).

## Features

- Native desktop UI (PySide6, dark and light themes): a sidebar shell with seven pages (Dashboard, Profile, Jobs, Campaign, Tracker, Activity, Settings) and a centralized design system (reusable cards, stat tiles, status chips, drawers, path fields and segmented controls); dashboard setup checklist, resume preview, sortable/filterable jobs table with description editor, background batch runs with live stats and draft review, tracker with filters/Kanban, activity with scheduled and past runs, and settings
- Keyboard shortcuts and menu actions for the common workflows
- Multi-tier resume extraction with fallback: `pypdf` -> `pdfplumber` -> Tesseract OCR (`pdf2image` + `pytesseract`)
- SHA-256 resume caching in SQLite (avoids re-parsing/OCR when the same PDF is used again)
- Gemini-powered job evaluation + draft generation (strict JSON response) with retry/backoff and a persistent response cache
- Gmail SMTP send with resume PDF attachment (SSL on 465, STARTTLS fallback on 587), or Gmail API sending over HTTPS with OAuth2
- SQLite tracking + deduplication (skips recipients already marked `sent`) plus pipeline stages, notes, follow-up reminders, IMAP reply detection and a suppression list
- Scheduling, named resume profiles, cover-letter tone/length, bounded parallel evaluation, send throttling and a daily cap
- Reliability: atomic file writes, WAL + indexes, transactional schema migrations, rotating database backups, interrupted-run recovery, rotating logs and a crash reporter
- Security: prompt-injection guards, OS keychain credential storage, single-instance guard, optional update check
- CLI flags for resume path, CSV path, score threshold, dry-run/send, interactive approval, and forced OCR
- Windows packaging: PyInstaller onedir bundle, Inno Setup installer, portable ZIP, optional Authenticode signing

## Project structure

```text
.
├── data/
│   ├── jobs.csv              # Input queue (company, role, hr_email, job_description)
│   └── applications.db       # Auto-created SQLite database
├── app/                      # PySide6 desktop application
│   ├── __main__.py           # Desktop entrypoint (python -m app)
│   ├── main_window.py        # Re-exports the redesigned window from ui/
│   ├── theme.py              # Dark/light Qt palettes + shared stylesheet
│   ├── theme_qss.py          # Tokenized Qt stylesheet template
│   ├── database.py           # history.db storage (runs, schedules, settings, geometry)
│   ├── settings.py           # Persisted desktop preferences
│   ├── context.py            # Shared state between pages
│   ├── workers.py            # QThreadPool batch/task workers
│   ├── backups.py            # Rotating SQLite backups
│   ├── credentials.py        # OS keychain storage (+ .env fallback)
│   ├── logging_setup.py      # Rotating logs + crash hooks
│   ├── replies.py            # IMAP reply detection
│   ├── scheduler.py          # Persisted scheduled runs
│   ├── single_instance.py    # One-window guard
│   ├── updates.py            # Optional update check
│   ├── validation.py         # Startup configuration checks
│   └── widgets/              # Legacy tab dialogs (Resume, Jobs, Run, History, Settings)
├── ui/                      # Redesigned desktop UI package
│   ├── main_window.py       # Sidebar shell + navigation
│   ├── app_state.py         # Shared state service (settings, data-change signals)
│   ├── utils.py             # Shared helpers (timestamps, etc.)
│   ├── pages/               # One module per page (dashboard, profile, jobs, campaign, tracker, activity, settings)
│   ├── widgets/             # Reusable widgets (card, stat tile, status chip, empty state, drawer, path field, segmented)
│   └── theme/               # Design tokens, theme.qss and apply_theme
├── src/
│   ├── __init__.py
│   ├── batch.py              # Reusable batch pipeline (CLI + UI)
│   ├── db.py                 # SQLite schema/migrations, tracking, cache, suppression
│   ├── migrations.py         # Transactional PRAGMA user_version migrations
│   ├── fsutil.py             # Atomic writes + file permission hardening
│   ├── errors.py             # Error taxonomy and classification
│   ├── gmail_api.py          # Gmail API sending with OAuth2
│   ├── resume_parser.py      # Multi-tier PDF extractor + SHA-256 cache
│   ├── llm_matcher.py        # Gemini matcher (prompt, retries, cache keys)
│   └── mailer.py             # Gmail SMTP sender with fallback
├── assets/                   # App icon
├── installer/                # Inno Setup script, version info (generated)
├── tools/                    # Icon generation + version sync
├── .github/workflows/ci.yml   # Windows CI (ruff, mypy, pytest, PyInstaller)
├── main.py                   # CLI entrypoint
├── desktop.py                # Desktop launcher (used by PyInstaller)
├── JobApplyBot.spec          # PyInstaller build spec
├── build.ps1                 # Build bundle (+ optional installer/signing)
├── package_portable.ps1      # Build portable ZIP
├── pyproject.toml            # Ruff, mypy, pytest and coverage config
├── requirements.lock         # Pinned full environment
├── .env.example              # Environment variable template
├── requirements.txt
└── README.md
```

## Requirements

- Python 3.10+ (recommended)
- A Gemini API key (Google AI Studio)
- A Gmail account + Gmail App Password (only required if you want to actually send emails)
- Optional (only for scanned/image PDFs): Tesseract OCR + Poppler

## 1) Setup

### 1.1 Create and activate a virtual environment (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, run this once in the same shell and retry:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 1.2 Install Python dependencies

```powershell
pip install -r requirements.txt
```

## 2) Configure environment variables

### 2.1 Create your `.env` file

```powershell
Copy-Item .env.example .env
```

Edit `.env`:

```env
GEMINI_API_KEY=your_real_gemini_api_key
# Optional: override the Gemini model (useful if the default is unavailable for your account)
# GEMINI_MODEL=gemini-3.5-flash-lite

GMAIL_ADDRESS=you@gmail.com
GMAIL_APP_PASSWORD=your_gmail_app_password
```

### 2.2 Notes on credentials

- `GEMINI_API_KEY`: required for evaluation/drafting (including dry-runs).
- `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`: required only when using `--send`.
- `GMAIL_APP_PASSWORD` must be a **Gmail App Password** (not your normal Gmail password). App Passwords require 2-Step Verification on the Google account.
- Never commit `.env`.

## 3) Prepare your input files

### 3.1 Resume PDF

Place your resume at:

```text
data/resume.pdf
```

Or pass a different file with `--resume`:

```powershell
python main.py --resume "C:\path\to\your_resume.pdf"
```

The resume is parsed at runtime. The extracted text is cached in SQLite by file hash (SHA-256), so unchanged resumes are not re-parsed on every run.

### 3.2 Jobs CSV

Edit `data/jobs.csv` (or provide another CSV with `--csv`). Required columns:

```csv
company,role,hr_email,job_description
```

Example:

```csv
company,role,hr_email,job_description
Acme Automation,Backend Automation Developer,hr@acmeautomation.example,"Build Python services, integrate APIs, automate workflows, and maintain data pipelines."
```

## 4) Optional: OCR setup (only for scanned/image PDFs)

The parser tries text extraction in this order:

1. `pypdf`
2. `pdfplumber` (fallback if text is too small/empty)
3. Tesseract OCR via `pdf2image` + `pytesseract` (fallback for scanned/image PDFs)

If your PDF has selectable text, OCR is usually not needed.

### 4.1 Install Tesseract OCR

- Windows (example): install UB Mannheim Tesseract or use:
  ```powershell
  winget install UB-Mannheim.TesseractOCR
  ```
- Ensure `tesseract` is available on PATH.

### 4.2 Install Poppler

`pdf2image` needs Poppler to render PDF pages.

- Install Poppler on Windows and add its `bin` folder to PATH, **or**
- Set a `POPPLER_PATH` environment variable pointing to Poppler's `bin` directory.

If OCR is triggered but Tesseract/Poppler is missing, the app will stop with a clear error message telling you what's missing.

## 5) Usage

> Tip: Run commands from the project root with the virtual environment activated.

### 5.1 Quick smoke tests (safe, no API calls, no emails)

```powershell
python -m unittest discover -s tests -v
python main.py --help
```

### 5.2 Dry-run (recommended first test, no emails sent)

This evaluates jobs and drafts emails, but **does not send** anything.

```powershell
python main.py --resume data/resume.pdf --csv data/jobs.csv --min-score 70
```

What happens:
- Resume is extracted (or loaded from cache)
- Each job is scored by Gemini against the extracted resume text
- Draft subject/body is printed
- Qualifying drafts are logged to SQLite as `dry_run`

### 5.3 Interactive dry-run (review each draft)

```powershell
python main.py --interactive
```

For each qualifying job you will be prompted:

```text
[s]end / [k]ip / [q]uit
```

- `s` = approve (sends only if `--send` is also passed; otherwise logs as dry-run)
- `k` = skip this job
- `q` = quit the batch

### 5.4 Actually send emails

Only after the dry-run output looks correct:

```powershell
python main.py --send --interactive
```

This uses Gmail SMTP SSL (`smtp.gmail.com:465`) and attaches your resume PDF. The sender display name and attachment filename are derived from the applicant name extracted from the resume.

### 5.5 Force OCR (bypass cache)

```powershell
python main.py --force-ocr
```

Use this to test OCR extraction or force a fresh OCR pass even if the resume hash is already cached.

### 5.6 Override the Gemini model

If the default model is unavailable for your API key/account, pass a model explicitly:

```powershell
python main.py --model gemini-3.5-flash-lite
```

Or set `GEMINI_MODEL` in `.env`.

## 6) Desktop app (PySide6)

Launch the GUI:

```powershell
python desktop.py
# or
python -m app
```

The desktop app wraps the same pipeline in a native Qt UI with a sidebar navigation (pages: Dashboard, Profile, Jobs, Campaign, Tracker, Activity, Settings):

- **Dashboard**: setup checklist (Resume, Jobs, Gemini key, Gmail connection), all-time stats (sent, dry-run, skipped, follow-ups due), next scheduled run, and the primary **Start campaign** action.
- **Profile**: pick (or drag in) the resume PDF (the only place it is chosen), resume profiles as selectable cards, extraction with multi-tier fallback and optional OCR, extracted text preview.
- **Jobs**: load the CSV into a sortable, filterable table (or drag the file onto the page), search, add/duplicate/remove rows via a side editor drawer with unsaved-changes tracking, and save back with validation (required fields + duplicate HR emails).
- **Campaign**: read-only source summary, matching settings (Gemini model, minimum fit score) and sending options (Dry-run/Send emails, delivery method, delay, daily cap, eval workers, review each draft, cover-letter tone/length). Live stat tiles, progress bar with elapsed/ETA, a results table, and a collapsible log with copy/save/clear.
- **Tracker**: applications table with status/stage filters, search, pagination, a Kanban toggle grouped by stage, and a detail drawer with copy buttons plus tracking actions (mark as sent, suppress recipient, delete).
- **Activity**: upcoming scheduled runs (with cancel) and expandable past runs with draft/error details; a run's settings can be reused into Campaign.
- **Settings**: accounts (Gemini API key, Gmail method), defaults, suppression list, appearance (theme, auto-update), and data/database info.

Common shortcuts: `Ctrl+O` open jobs CSV, `Ctrl+S` save jobs CSV, `Ctrl+R` start campaign, `Ctrl+.` stop run, `Ctrl+1…7` switch pages, `Ctrl+Enter` start a campaign.

Window geometry and the selected page are restored on the next launch.

Where data lives:

- **Installed build**: `%APPDATA%\JobApplyBot\history.db`, with the default applications database and `.env` in the same folder.
- **Portable build** (`portable.flag` next to the executable, or `JOB_APPLY_BOT_PORTABLE=1`): everything lives in `data\` next to the executable.
- **Development**: `data\` in the repo and `.env` in the project root.

Credentials can be saved from the Settings page or edited in `.env` directly. On Windows the Gemini key and Gmail App Password are stored in the **Windows Credential Manager** when available, falling back to `.env`.

### 6.1 Reliability, logs and backups

- Both SQLite databases use WAL mode with indexes, transactional schema migrations (`PRAGMA user_version`) and automatic startup backups in `backups\` (7 kept, per database).
- The Tracker page can mark, delete or clear application records; a backup is taken before clearing everything.
- Runs interrupted by a crash are marked failed on the next launch, and the Activity page can reuse a past run's settings.
- Rotating logs live in `logs\app.log` (2 MB × 5). Uncaught errors are logged and shown in a crash dialog.
- Gemini calls retry transient errors with exponential backoff, and evaluations are cached by prompt version + resume + job + model + tone/length.
- The update check uses this repository's GitHub releases by default. Override `JOB_APPLY_BOT_UPDATE_URL` with a JSON manifest (`{"version", "url", "notes", "assets"}`) or another GitHub API URL, or set it to `off` to disable checks.
- In the installed Windows build, an available update can be downloaded and installed from the dialog (or automatically via **Settings → General → Updates**). The installer is SHA-256 verified against the release asset digest (or a published `checksums.txt`) before it runs, then restarts the app.

### 6.2 Gmail API (OAuth2) instead of SMTP

When App Passwords are unavailable (or SMTP is blocked), the app can send through the Gmail API over HTTPS:

1. Open the [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the **Gmail API**.
2. Configure the **OAuth consent screen** (External + add yourself as a test user, or Internal for Workspace). In Testing mode Google expires the token after 7 days; publish the app for long-lived tokens.
3. Create credentials → **OAuth client ID** → **Desktop app**, then download the JSON.
4. In the app: **Settings → Gmail API (OAuth2)** → select the JSON → **Connect Gmail…** and approve in the browser.
5. In the **Campaign** page choose **Delivery → Gmail API (OAuth)** (or leave it on Auto).

The OAuth token is stored in `gmail_token.json` inside the app data folder (`%APPDATA%\JobApplyBot` or portable `data\`). The CLI can use it with `--gmail-api --gmail-token <path>`.

## 7) Building the Windows app

Build-only dependencies:

```powershell
pip install -r requirements-build.txt
winget install JRSoftware.InnoSetup   # only needed for the installer
```

Build commands:

```powershell
.\build.ps1               # tests + PyInstaller onedir bundle -> dist\JobApplyBot\JobApplyBot.exe
.\build.ps1 -Installer     # also compiles installer\Output\JobApplyBot-Setup-<version>.exe
.\package_portable.ps1     # bundle + portable flag/data -> dist\JobApplyBot-portable.zip
```

The version lives in `app/version.py`; the build syncs it into `installer/version.iss` and `installer/version_info.txt` automatically, so the exe and installer metadata always match.

Optional code signing (requires the Windows SDK for `signtool.exe`):

```powershell
$env:JOB_APPLY_BOT_CERT_PFX = "C:\path\to\cert.pfx"
$env:JOB_APPLY_BOT_CERT_PASSWORD = "..."
.\build.ps1 -Installer -Sign
```

CI (`.github/workflows/ci.yml`) runs on `windows-latest`: ruff, mypy, pytest with a coverage gate, then a PyInstaller build artifact.

## 8) Publishing an update

Update checks point at this repository's latest GitHub release by default:

1. Bump `app/version.py` (for example `1.3.8`) and rebuild: `.\build.ps1 -Installer`.
2. On GitHub: **Releases → Draft a new release**, tag it `v1.3.8`, add notes, and attach `JobApplyBot-Setup-1.3.8.exe` and/or `JobApplyBot-portable.zip`.
3. Publish the release. Running apps compare versions on startup (and via **Help → Check for updates**) and show an "Update available" link in the status bar.

In the installed Windows build, **Check for updates** offers **Download and install**: the app downloads `JobApplyBot-Setup-<version>.exe`, verifies its SHA-256 against the asset digest published by GitHub (or a `checksums.txt` / `SHA256SUMS` asset), runs the silent installer, and restarts itself. If no checksum is published the install button is refused and only the release page is offered. Portable and development builds only show the link.

To use a different source, set `JOB_APPLY_BOT_UPDATE_URL` to a JSON manifest (`{"version": "1.4.0", "url": "https://…", "notes": "…", "assets": [{"name": "JobApplyBot-Setup-1.4.0.exe", "url": "https://…", "sha256": "…"}]}`) or another GitHub release API URL. Set it to `off` to disable checks.

Optional OCR tools can be bundled for the portable build by placing them in `vendor\`:

```text
vendor\
├── tesseract\tesseract.exe
└── poppler\bin\pdftoppm.exe
```

The app picks these up automatically when present (otherwise install Tesseract/Poppler on PATH or set `POPPLER_PATH`).

## CLI options

- `--resume <path>`: Resume PDF path (default: `data/resume.pdf`)
- `--csv <path>`: Jobs CSV path (default: `data/jobs.csv`)
- `--min-score <int>`: Minimum fit score (1-100) to qualify (default: `70`)
- `--send`: Actually send emails (default is dry-run)
- `--interactive`: Prompt `[s]end / [k]ip / [q]uit` for each qualifying draft
- `--force-ocr`: Bypass cache and force Tesseract OCR extraction
- `--db <path>`: SQLite DB path (default: `data/applications.db`)
- `--model <name>`: Gemini model name (default: `GEMINI_MODEL` env var or `gemini-3.5-flash-lite`)
- `--gmail-api`: Send via the Gmail API (OAuth2 token) instead of SMTP
- `--gmail-token <path>`: OAuth token JSON for `--gmail-api` (default: `GMAIL_TOKEN_PATH`)
- `--send-delay <seconds>`: Pause between emails (default: `0`)
- `--max-sends-per-day <n>`: Stop after n sends today (default: `0` = unlimited)
- `--evaluate-workers <1-5>`: Concurrent Gemini evaluations (default: `1`)
- `--tone <name>`: Cover-letter tone: `professional`, `friendly`, `confident`, `concise`
- `--length <name>`: Cover-letter length: `short` (100 words), `medium` (180), `detailed` (250)

## Data, caching, and deduplication

The CLI auto-creates `data/applications.db` (the desktop app uses the path configured in Settings) with two tables:

- `applications`: logs processed applications
  - columns: `id`, `company`, `role`, `recipient_email` (UNIQUE), `fit_score`, `subject`, `body`, `status` (`dry_run`, `sent`, `skipped`), `stage`, `notes`, `follow_up_at`, `applied_at` (ISO timestamp)
- `resume_cache`: caches resume extraction
  - columns: `file_hash` (PRIMARY KEY), `extracted_text`, `extraction_method`, `updated_at`
- `llm_cache`: cached Gemini evaluations (keyed by prompt version, resume, job, model, tone and length)
- `suppressed_contacts`: do-not-contact addresses with an optional reason

Behavior:
- If a `recipient_email` was already marked as `sent`, the job is skipped.
- Re-processing a recipient updates its existing record instead of failing on the UNIQUE constraint; a `sent` record is never downgraded.
- Resume extraction is cached by SHA-256 hash of the PDF file. If the PDF changes, a new hash is computed and extraction runs again.
- `--force-ocr` bypasses the cache and forces OCR.

## Troubleshooting

- **`GEMINI_API_KEY is missing`**: create `.env` and set `GEMINI_API_KEY`.
- **Gemini `404 NOT_FOUND` / model unavailable**: the model may have been retired. Pick another model in Settings (desktop) or with `--model`; `gemini-3.5-flash-lite` is the current default. Retired saved values are migrated automatically.
- **`--send requires GMAIL_ADDRESS and GMAIL_APP_PASSWORD`**: add Gmail credentials to `.env` (App Password required).
- **SMTP `Connection unexpectedly closed`**: if the ports connect but login is closed, the App Password is invalid. Gmail App Passwords are 16 characters (regenerate at https://myaccount.google.com/apppasswords with 2-Step Verification enabled, and make sure `GMAIL_ADDRESS` is that same account). Otherwise check VPN/firewall/ISP blocking of ports 465 and 587; the app retries 587 with STARTTLS automatically.
- **Tesseract/Poppler error during OCR**: install the missing dependency and ensure it’s on PATH (or set `POPPLER_PATH`).
- **No text extracted / poor extraction**: try `--force-ocr` (for scanned PDFs) and confirm Tesseract/Poppler are installed.
- **Want to test safely before sending**: use dry-run (default) and `--interactive`; test with your own email address in `data/jobs.csv` before real outreach.
- **Scheduled run was missed**: schedules start only while the app is open; runs more than 10 minutes overdue are marked missed.
- **Reply check fails**: IMAP needs `GMAIL_ADDRESS` + `GMAIL_APP_PASSWORD`; the Gmail API OAuth token cannot be used for IMAP.
- **Update check does nothing**: set `JOB_APPLY_BOT_UPDATE_URL` to your manifest or GitHub release API URL.

## Development / tests

The full suite (CLI, desktop UI, packaging metadata) runs with pytest; Qt runs offscreen:

```powershell
python -m pytest -q
python -m pytest -q --cov=app --cov=src --cov-report=term
ruff check .
mypy app src
```

It covers:
- DB schema/migrations, tracking, caching, suppression and pagination
- Resume parser fallback logic and OCR-missing-dependency handling (mocked)
- LLM prompts, retries, model resolution and cache keys (mocked)
- Batch pipeline outcomes, throttling, parallelism and error categories
- Mailer/Gmail API behavior (mocked), `.env` handling and atomic writes
- Desktop widgets, theming, scheduler, backups, logging and settings persistence
