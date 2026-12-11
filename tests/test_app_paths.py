"""Tests for app.paths."""

from __future__ import annotations

from pathlib import Path

from app import paths


def test_app_data_dir_uses_appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "0")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert paths.app_data_dir() == tmp_path / "JobApplyBot"
    assert paths.history_db_path() == tmp_path / "JobApplyBot" / "history.db"


def test_portable_mode_uses_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "1")
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    assert paths.is_portable()
    assert paths.app_data_dir() == tmp_path / "data"
    assert paths.default_applications_db_path() == tmp_path / "data" / "applications.db"


def test_portable_flag_file(monkeypatch, tmp_path):
    monkeypatch.delenv("JOB_APPLY_BOT_PORTABLE", raising=False)
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    assert not paths.is_portable()
    (tmp_path / "portable.flag").write_text("", encoding="utf-8")
    assert paths.is_portable()


def test_resource_path_in_development():
    resolved = paths.resource_path("assets/icon.ico")
    assert resolved == paths.project_root() / "assets" / "icon.ico"


def test_env_file_locations(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))

    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "1")
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    assert paths.env_file_path() == tmp_path / "data" / ".env"

    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "0")
    assert paths.env_file_path() == paths.project_root() / ".env"

    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    assert paths.env_file_path() == tmp_path / "roaming" / "JobApplyBot" / ".env"
