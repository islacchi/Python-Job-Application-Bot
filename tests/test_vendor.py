"""Tests for bundled vendor tool discovery."""

from __future__ import annotations

from src import resume_parser


def test_vendor_dir_prefers_bundle(monkeypatch, tmp_path):
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    monkeypatch.setattr(resume_parser.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert resume_parser._vendor_dir() == vendor


def test_vendor_dir_returns_none_when_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(resume_parser.sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(resume_parser.sys, "frozen", False, raising=False)
    # Point the development fallback at an empty folder.
    monkeypatch.setattr(
        resume_parser,
        "__file__",
        str(tmp_path / "src" / "resume_parser.py"),
    )
    assert resume_parser._vendor_dir() is None
