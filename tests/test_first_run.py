"""Tests for the first-run onboarding dialog."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from app import database
from app.widgets.first_run import FirstRunDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_first_run_saves_settings_and_credentials(qapp, context, tmp_path, monkeypatch):
    from app import credentials, paths

    env_file = tmp_path / ".env"
    monkeypatch.setattr(paths, "env_file_path", lambda: env_file)
    monkeypatch.setattr(credentials, "available", lambda: False)

    dialog = FirstRunDialog(context)
    dialog.resume_edit.setText(str(tmp_path / "cv.pdf"))
    dialog.csv_edit.setText(str(tmp_path / "jobs.csv"))
    dialog.api_key_edit.setText("key-123")
    dialog.gmail_edit.setText("me@gmail.com")
    dialog._save()

    assert context.settings.resume_path == str(tmp_path / "cv.pdf")
    assert database.get_setting(context.history, "app.onboarded") == "1"
    text = env_file.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=key-123" in text
    assert "GMAIL_ADDRESS=me@gmail.com" in text


def test_first_run_requires_paths(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args[1:])
    )
    dialog = FirstRunDialog(context)
    dialog.resume_edit.setText("")
    dialog._save()
    assert warnings
    assert database.get_setting(context.history, "app.onboarded") is None


def test_first_run_skip_marks_onboarded(qapp, context):
    dialog = FirstRunDialog(context)
    dialog._skip()
    assert database.get_setting(context.history, "app.onboarded") == "1"
    assert dialog.result() == QDialog.DialogCode.Rejected
