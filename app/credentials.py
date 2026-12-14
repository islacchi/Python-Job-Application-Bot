"""Credential storage backed by the OS keychain (Windows Credential Manager).

Falls back to the plaintext ``.env`` file when no keyring backend is available.
"""

from __future__ import annotations

import os
from pathlib import Path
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


def persist_credentials(updates: dict[str, str], env_path: str | Path) -> str:
    """Save credentials to the keychain when possible, else to ``.env``.

    Returns a human-readable status message. Raises OSError if the env file
    cannot be written.
    """
    from app.envfile import update_env_file

    stored_securely = False
    if available():
        stored_securely = all(
            set_secret(name, updates.get(name, "")) for name in SECRET_FIELDS
        )
    if stored_securely:
        # Secrets live in the OS keychain; keep only the address in .env.
        env_updates = {
            "GEMINI_API_KEY": "",
            "GMAIL_APP_PASSWORD": "",
            "GMAIL_ADDRESS": updates.get("GMAIL_ADDRESS", ""),
        }
    else:
        env_updates = dict(updates)
    update_env_file(env_path, env_updates)
    for key, value in updates.items():
        if value:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)
    if stored_securely:
        return f"API key and app password saved to {backend_name()}; address saved to {env_path}."
    return f"Credentials saved to {env_path}."
