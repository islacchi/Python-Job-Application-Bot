"""Shared pytest configuration and fixtures."""

from __future__ import annotations

import os

# Qt must run offscreen in headless test environments.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import database, paths  # noqa: E402
from app.context import AppContext  # noqa: E402
from app.settings import AppSettings  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def context(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "1")
    monkeypatch.delenv("JOB_APPLY_BOT_UPDATE_URL", raising=False)
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    conn = database.init_history_db(tmp_path / "history.db")
    settings = AppSettings(
        resume_path=str(tmp_path / "resume.pdf"),
        csv_path=str(tmp_path / "jobs.csv"),
        db_path=str(tmp_path / "applications.db"),
    )
    ctx = AppContext(settings, conn)
    yield ctx
    ctx.close()
    conn.close()
