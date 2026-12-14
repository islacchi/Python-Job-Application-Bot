"""Small filesystem helpers shared by the CLI and the desktop app."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


def restrict_permissions(path: str | Path) -> bool:
    """Limit a file to the current user (icacls on Windows, chmod elsewhere)."""
    target = Path(path)
    if not target.exists():
        return False
    if os.name == "nt":
        import getpass

        user = os.environ.get("USERNAME") or getpass.getuser()
        try:
            result = subprocess.run(
                ["icacls", str(target), "/inheritance:r", "/grant:r", f"{user}:F"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0
    try:
        target.chmod(0o600)
    except OSError:
        return False
    return True


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8") -> None:
    """Write ``text`` to ``path`` atomically (temp file + replace).

    A crash or exception can never leave a half-written file behind: the
    original file stays intact until the new content is complete.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
