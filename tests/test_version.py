"""Version metadata stays in sync with the installer files."""

from __future__ import annotations

import re
from pathlib import Path

from app.version import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_version_format():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


def test_installer_metadata_matches():
    version_iss = (ROOT / "installer" / "version.iss").read_text(encoding="utf-8")
    assert f'"{__version__}"' in version_iss
    info = (ROOT / "installer" / "version_info.txt").read_text(encoding="utf-8")
    assert f'StringStruct("FileVersion", "{__version__}")' in info
