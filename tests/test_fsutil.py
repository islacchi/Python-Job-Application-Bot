"""Tests for atomic file writes."""

from __future__ import annotations

import pytest

from src import fsutil
from src.fsutil import atomic_write_text


def test_atomic_write_creates_and_replaces(tmp_path):
    target = tmp_path / "nested" / "file.txt"
    atomic_write_text(target, "first")
    assert target.read_text(encoding="utf-8") == "first"
    atomic_write_text(target, "second")
    assert target.read_text(encoding="utf-8") == "second"
    assert list(target.parent.glob("*.tmp")) == []


def test_atomic_write_keeps_original_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "file.txt"
    target.write_text("original", encoding="utf-8")

    def failing_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(fsutil.os, "replace", failing_replace)
    with pytest.raises(OSError):
        atomic_write_text(target, "new content")

    assert target.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_jobs_is_atomic(tmp_path, monkeypatch):
    from src import batch

    target = tmp_path / "jobs.csv"
    batch.save_jobs(target, [{"company": "A", "role": "R", "hr_email": "e@x", "job_description": "D"}])
    original = target.read_text(encoding="utf-8")
    assert "A" in original

    def failing_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(fsutil.os, "replace", failing_replace)
    with pytest.raises(OSError):
        batch.save_jobs(target, [{"company": "B", "role": "R2", "hr_email": "e2@x", "job_description": "D2"}])
    assert target.read_text(encoding="utf-8") == original
    assert list(tmp_path.glob("*.tmp")) == []


def test_restrict_permissions(tmp_path):
    target = tmp_path / "secret.txt"
    target.write_text("token", encoding="utf-8")
    assert fsutil.restrict_permissions(target)


def test_restrict_permissions_missing_file(tmp_path):
    assert not fsutil.restrict_permissions(tmp_path / "missing.txt")
