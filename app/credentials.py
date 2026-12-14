"""Credential storage backed by the OS keychain (Windows Credential Manager).

Falls back to the plaintext ``.env`` file when no keyring backend is available.
"""

from __future__ import annotations

import os
from typing import Optional

SERVICE = "JobApplyBot"
SECRET_FIELDS = ("GEMINI_API_KEY", "GMAIL_APP_PASSWORD")


def _keyring():
    try:
        import keyring

        return keyring
    except Exception:  # pragma: no cover - keyring is a declared dependency
        return None


def backend_name() -> Optional[str]:
    """Name of the active keyring backend, or None when unavailable."""
    keyring = _keyring()
    if keyring is None:
        return None
    try:
        backend = keyring.get_keyring()
        if getattr(backend, "priority", 0) <= 0:
            return None
        return str(backend.name)
    except Exception:
        return None


def available() -> bool:
    return backend_name() is not None


def get_secret(name: str) -> Optional[str]:
    keyring = _keyring()
    if keyring is None:
        return None
    try:
        return keyring.get_password(SERVICE, name)
    except Exception:
        return None


def set_secret(name: str, value: str) -> bool:
    """Store (or delete, for an empty value) a secret. Returns success."""
    keyring = _keyring()
    if keyring is None:
        return False
    try:
        if value:
            keyring.set_password(SERVICE, name, value)
        else:
            try:
                keyring.delete_password(SERVICE, name)
            except Exception:
                pass
        return True
    except Exception:
        return False


def delete_secret(name: str) -> bool:
    return set_secret(name, "")


def load_into_environment(fields: tuple[str, ...] = SECRET_FIELDS) -> list[str]:
    """Copy stored secrets into ``os.environ`` (without overriding real env vars)."""
    loaded = []
    for name in fields:
        value = get_secret(name)
        if value and not os.environ.get(name):
            os.environ[name] = value
            loaded.append(name)
    return loaded
