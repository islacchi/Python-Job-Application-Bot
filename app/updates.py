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


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str = ""
    notes: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """Turn ``v1.2.3-beta`` into ``(1, 2, 3)`` for comparison."""
    match = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or "")
    if not match:
        return (0,)
    return tuple(int(part) for part in match.groups() if part is not None)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def update_url() -> str | None:
    value = (os.environ.get(UPDATE_URL_ENV) or "").strip()
    return value or None


def _from_payload(payload: dict) -> UpdateInfo:
    if "version" in payload:
        return UpdateInfo(
            version=str(payload.get("version", "")).lstrip("v"),
            url=str(payload.get("url", "")),
            notes=str(payload.get("notes", "")),
        )
    return UpdateInfo(
        version=str(payload.get("tag_name", "")).lstrip("v"),
        url=str(payload.get("html_url", "")),
        notes=str(payload.get("body", "")),
    )


def check_for_update(url: str | None = None, timeout: int = 10) -> UpdateInfo | None:
    """Return update details when a newer version exists, else None.

    Network/configuration problems are treated as "no update" so an offline
    machine never sees an error dialog.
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
    except Exception:  # noqa: BLE001 - offline/invalid manifest means no update
        return None
    if not isinstance(payload, dict):
        return None
    info = _from_payload(payload)
    if not info.version or not is_newer(info.version):
        return None
    return info
