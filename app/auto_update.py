"""Download, verify and launch Windows installer updates.

The installer is only executed after its SHA-256 checksum has been verified
against the release metadata (or a published checksum file). This keeps a
tampered or corrupted download from running silently.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from threading import Event

from app import paths
from app.updates import ReleaseAsset, UpdateInfo

INSTALLER_PREFIX = "JobApplyBot-Setup-"
CHECKSUM_MARKERS = ("sha256sums", "checksums", "sha256")
CHUNK_SIZE = 256 * 1024
ProgressCallback = Callable[[int, int], None]


def can_auto_update() -> bool:
    """Only installed Windows builds can replace themselves safely."""
    return sys.platform == "win32" and paths.is_frozen() and not paths.is_portable()


def updates_dir() -> Path:
    return paths.app_data_dir() / "updates"


def installer_asset(info: UpdateInfo) -> ReleaseAsset | None:
    """Find the installer matching the release version."""
    expected = f"{INSTALLER_PREFIX}{info.version}.exe".lower()
    for asset in info.assets:
        if asset.name.lower() == expected:
            return asset
    return None


def checksum_asset(info: UpdateInfo) -> ReleaseAsset | None:
    for asset in info.assets:
        name = asset.name.lower()
        if any(marker in name for marker in CHECKSUM_MARKERS):
            return asset
    return None


def parse_checksum(text: str, filename: str) -> str | None:
    """Find a SHA-256 for ``filename`` in a checksums file."""
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        target = parts[-1].lstrip("*")
        if target == filename and re.fullmatch(r"[0-9a-f]{64}", digest):
            return digest
    single = text.strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", single):
        return single
    return None


def _download_text(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "JobApplyBot-Update"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.read().decode("utf-8", errors="replace")


def expected_sha256(info: UpdateInfo, asset: ReleaseAsset) -> str | None:
    """Checksum from the asset digest, else from a published checksums file."""
    digest = (asset.digest or "").strip().lower()
    if digest.startswith("sha256:"):
        value = digest.split(":", 1)[1]
        if re.fullmatch(r"[0-9a-f]{64}", value):
            return value
    checksums = checksum_asset(info)
    if checksums is not None:
        try:
            text = _download_text(checksums.url)
        except Exception:  # noqa: BLE001 - treated as "no checksum available"
            return None
        return parse_checksum(text, asset.name)
    return None


def download_and_verify(
    url: str,
    destination: str | Path,
    expected_sha256: str | None = None,
    on_progress: ProgressCallback | None = None,
    cancel: Event | None = None,
) -> Path:
    """Stream a download, verify its hash, then move it into place."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "JobApplyBot-Update"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response, part.open(
            "wb"
        ) as handle:  # noqa: S310
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("Update download cancelled.")
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
        actual = digest.hexdigest()
        if expected_sha256 and actual != expected_sha256.lower():
            raise ValueError(
                "The downloaded installer failed checksum verification and was discarded."
            )
        part.replace(target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return target


def download_update(
    info: UpdateInfo,
    asset: ReleaseAsset,
    folder: str | Path | None = None,
    on_progress: ProgressCallback | None = None,
    cancel: Event | None = None,
) -> Path:
    """Download and verify the release installer, returning its path."""
    sha256 = expected_sha256(info, asset)
    if not sha256:
        raise ValueError(
            "No SHA-256 checksum is published for the installer, so it cannot be "
            "verified automatically. Download it from the release page instead."
        )
    destination = Path(folder) / asset.name if folder is not None else updates_dir() / asset.name
    return download_and_verify(asset.url, destination, sha256, on_progress, cancel)


def installer_command(path: str | Path) -> list[str]:
    """Silent Inno Setup command that closes and restarts the app."""
    return [str(path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]


def launch_installer(path: str | Path) -> subprocess.Popen:
    """Start the installer detached so it survives the app exiting."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(installer_command(path), creationflags=flags, close_fds=True)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()
