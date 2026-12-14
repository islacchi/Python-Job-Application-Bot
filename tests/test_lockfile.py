"""The lockfile stays pinned and covers the runtime requirements."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def lock_entries() -> list[str]:
    text = (ROOT / "requirements.lock").read_text(encoding="utf-8-sig")
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_lockfile_is_pinned():
    entries = lock_entries()
    assert entries
    assert all("==" in entry for entry in entries)


def test_lockfile_covers_runtime_requirements():
    lock = "\n".join(lock_entries()).lower()
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for line in runtime.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[<>=!~ ]", line)[0].strip().lower().replace("_", "-")
        assert f"{name}==" in lock, f"{name} missing from requirements.lock"
