"""Tests for .env reading and updating."""

from __future__ import annotations

from app.envfile import parse_env_file, update_env_file


def test_parse_env_file(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\nGEMINI_API_KEY=abc\nQUOTED=\"hello world\"\nSINGLE='x'\nEMPTY=\n",
        encoding="utf-8",
    )
    values = parse_env_file(path)
    assert values == {
        "GEMINI_API_KEY": "abc",
        "QUOTED": "hello world",
        "SINGLE": "x",
        "EMPTY": "",
    }


def test_parse_missing_file(tmp_path):
    assert parse_env_file(tmp_path / "missing.env") == {}


def test_update_env_file_preserves_comments_and_updates(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# keep me\nA=1\nB=2\n", encoding="utf-8")
    update_env_file(path, {"B": "20", "C": "3"})
    text = path.read_text(encoding="utf-8")
    assert "# keep me" in text
    assert "A=1" in text
    assert "B=20" in text
    assert "C=3" in text


def test_update_env_file_removes_empty_values(tmp_path):
    path = tmp_path / ".env"
    path.write_text("A=1\nB=2\n", encoding="utf-8")
    update_env_file(path, {"A": "", "C": ""})
    text = path.read_text(encoding="utf-8")
    assert "A=" not in text
    assert "B=2" in text
    assert "C=" not in text


def test_update_env_file_creates_file(tmp_path):
    path = tmp_path / "nested" / ".env"
    update_env_file(path, {"KEY": "value"})
    assert path.read_text(encoding="utf-8").strip() == "KEY=value"
