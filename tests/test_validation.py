"""Tests for startup configuration validation."""

from __future__ import annotations

import pytest

from app import paths
from app.settings import AppSettings
from app.validation import errors, validate_config


@pytest.fixture(autouse=True)
def no_gmail_token(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "gmail_token_path", lambda: tmp_path / "missing-token.json")


@pytest.fixture()
def settings(tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    jobs = tmp_path / "jobs.csv"
    jobs.write_text("company,role,hr_email,job_description\n", encoding="utf-8")
    return AppSettings(
        resume_path=str(resume),
        csv_path=str(jobs),
        db_path=str(tmp_path / "applications.db"),
        model="gemini-3.5-flash-lite",
        min_score=70,
    )


def test_valid_config_has_no_issues(settings):
    env = {
        "GEMINI_API_KEY": "key",
        "GMAIL_ADDRESS": "me@gmail.com",
        "GMAIL_APP_PASSWORD": "pw",
    }
    assert validate_config(settings, env) == []


def test_missing_api_key_is_error(settings):
    issues = validate_config(settings, {"GMAIL_ADDRESS": "a", "GMAIL_APP_PASSWORD": "b"})
    assert [issue.field for issue in errors(issues)] == ["GEMINI_API_KEY"]


def test_missing_files_are_warnings(settings, tmp_path):
    settings.resume_path = str(tmp_path / "nope.pdf")
    settings.csv_path = str(tmp_path / "nope.csv")
    issues = validate_config(
        settings,
        {"GEMINI_API_KEY": "key", "GMAIL_ADDRESS": "a", "GMAIL_APP_PASSWORD": "b"},
    )
    warnings = [issue for issue in issues if issue.level == "warning"]
    assert {issue.field for issue in warnings} == {"resume_path", "csv_path"}


def test_blank_paths_are_errors(settings):
    settings.resume_path = ""
    settings.csv_path = "  "
    issues = validate_config(
        settings,
        {"GEMINI_API_KEY": "key", "GMAIL_ADDRESS": "a", "GMAIL_APP_PASSWORD": "b"},
    )
    assert {"resume_path", "csv_path"} <= {issue.field for issue in errors(issues)}


def test_no_delivery_warning(settings):
    issues = validate_config(settings, {"GEMINI_API_KEY": "key"})
    assert any(issue.field == "GMAIL" for issue in issues)


def test_invalid_score_is_error(settings):
    settings.min_score = 0
    issues = validate_config(
        settings,
        {"GEMINI_API_KEY": "key", "GMAIL_ADDRESS": "a", "GMAIL_APP_PASSWORD": "b"},
    )
    assert any(issue.field == "min_score" for issue in errors(issues))
