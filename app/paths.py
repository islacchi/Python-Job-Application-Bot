"""Filesystem locations for the desktop application.

Two deployment modes are supported:

* Installed (default): runtime data lives in ``%APPDATA%\\JobApplyBot`` on
  Windows (or the platform equivalent).
* Portable: when a ``portable.flag`` file sits next to the executable (or the
  ``JOB_APPLY_BOT_PORTABLE`` environment variable is set), runtime data lives
  in the ``data`` folder next to the executable instead.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from app.version import APP_SLUG

_TRUE_VALUES = {"1", "true", "yes", "on"}


def is_frozen() -> bool:
    """Return True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """Return the application root (executable folder when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(relative: str) -> Path:
    """Resolve a bundled resource path (works in dev and PyInstaller builds)."""
    bundle_dir = getattr(sys, "_MEIPASS", None)
    base = Path(bundle_dir) if bundle_dir else project_root()
    return base / relative


def is_portable() -> bool:
    """Return True when portable mode is enabled."""
    override = os.environ.get("JOB_APPLY_BOT_PORTABLE")
    if override is not None:
        return override.strip().lower() in _TRUE_VALUES
    return (project_root() / "portable.flag").exists()


def app_data_dir() -> Path:
    """Return the directory holding runtime data (history, default DBs)."""
    if is_portable():
        return project_root() / "data"
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return root / APP_SLUG
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_SLUG
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / APP_SLUG


def default_data_dir() -> Path:
    """Directory used for default resume/CSV/database paths.

    In development and portable mode this is the repo's ``data`` folder, so the
    desktop app and the CLI share the same files. Installed builds use the
    per-user application data directory.
    """
    if is_portable() or not is_frozen():
        return project_root() / "data"
    return app_data_dir()


def history_db_path() -> Path:
    return app_data_dir() / "history.db"


def gmail_token_path() -> Path:
    """Saved OAuth token for Gmail API sending."""
    return app_data_dir() / "gmail_token.json"


def default_applications_db_path() -> Path:
    return default_data_dir() / "applications.db"


def default_resume_path() -> Path:
    return default_data_dir() / "resume.pdf"


def default_csv_path() -> Path:
    return default_data_dir() / "jobs.csv"


def env_file_path() -> Path:
    """Location of the ``.env`` file with API/email credentials.

    Development uses the project folder, portable builds use ``data`` next to
    the executable, and installed builds use the per-user data folder so the
    file stays writable.
    """
    if is_portable():
        return project_root() / "data" / ".env"
    if not is_frozen():
        return project_root() / ".env"
    return app_data_dir() / ".env"


def ensure_app_data_dir() -> Path:
    directory = app_data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory
