"""Update check against a manifest URL (optional, never blocks startup).

Set ``JOB_APPLY_BOT_UPDATE_URL`` to either:

* a JSON manifest: ``{"version": "1.3.0", "url": "https://...", "notes": "..."}``
* a GitHub "latest release" API URL (``tag_name`` / ``html_url`` / ``body``)
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass

from app.version import __version__

UPDATE_URL_ENV = "JOB_APPLY_BOT_UPDATE_URL"
DEFAULT_UPDATE_URL = (
    "https://api.github.com/repos/islacchi/Python-Job-Application-Bot/releases/latest"
)
_DISABLED_VALUES = {"off", "0", "none", "false", "disabled"}


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str
    digest: str = ""  # "sha256:<hex>" when published


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str = ""
    notes: str = ""
    assets: tuple[ReleaseAsset, ...] = ()


def parse_version(text: str) -> tuple[int, ...]:
    """Turn ``v1.2.3-beta`` into ``(1, 2, 3)`` for comparison."""
    match = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or "")
    if not match:
        return (0,)
    return tuple(int(part) for part in match.groups() if part is not None)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def update_url() -> str | None:
    """Manifest URL: env override, else the project's GitHub releases API."""
    value = (os.environ.get(UPDATE_URL_ENV) or "").strip()
    if value.lower() in _DISABLED_VALUES:
        return None
    return value or DEFAULT_UPDATE_URL


def _assets_from_payload(payload: dict) -> tuple[ReleaseAsset, ...]:
    assets = []
    for asset in payload.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", ""))
        url = str(asset.get("browser_download_url") or asset.get("url") or "")
        digest = str(asset.get("digest") or "")
        sha256 = str(asset.get("sha256") or "")
        if sha256 and not digest:
            digest = f"sha256:{sha256}"
        if name and url:
            assets.append(ReleaseAsset(name=name, url=url, digest=digest))
    return tuple(assets)


def _from_payload(payload: dict) -> UpdateInfo:
    if "version" in payload:
        return UpdateInfo(
            version=str(payload.get("version", "")).lstrip("v"),
            url=str(payload.get("url", "")),
            notes=str(payload.get("notes", "")),
            assets=_assets_from_payload(payload),
        )
    return UpdateInfo(
        version=str(payload.get("tag_name", "")).lstrip("v"),
        url=str(payload.get("html_url", "")),
        notes=str(payload.get("body", "")),
        assets=_assets_from_payload(payload),
    )


def check_for_update(
    url: str | None = None, timeout: int = 10, strict: bool = False
) -> UpdateInfo | None:
    """Return update details when a newer version exists, else None.

    Network/configuration problems are treated as "no update" so an offline
    machine never sees an error dialog. With ``strict=True`` they raise
    instead (used by the manual "Check for updates" action).
    """
    target = url or update_url()
    if not target:
        return None
    request = urllib.request.Request(
        target, headers={"User-Agent": f"JobApplyBot/{__version__}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - offline/invalid manifest means no update
        if strict:
            raise RuntimeError(f"Could not check for updates: {exc}") from exc
        return None
    if not isinstance(payload, dict):
        return None
    info = _from_payload(payload)
    if not info.version or not is_newer(info.version):
        return None
    return info
