"""Read and update ``.env`` files without losing comments or ordering."""

from __future__ import annotations

from pathlib import Path

from src.fsutil import atomic_write_text


def parse_env_file(path: str | Path) -> dict[str, str]:
    """Return the key/value pairs in an ``.env`` file (quotes stripped)."""
    env_path = Path(path)
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def update_env_file(path: str | Path, updates: dict[str, str]) -> None:
    """Update keys in an ``.env`` file in place.

    Existing comments and unrelated lines are preserved. Empty values remove
    the key from the file.
    """
    env_path = Path(path)
    env_path.parent.mkdir(parents=True, exist_ok=True)
    normalized = {key: str(value).strip() for key, value in updates.items()}

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in normalized:
                seen.add(key)
                value = normalized[key]
                if value:
                    output.append(f"{key}={value}")
                continue
        output.append(line)

    for key, value in normalized.items():
        if key not in seen and value:
            output.append(f"{key}={value}")

    text = "\n".join(output).rstrip("\n")
    atomic_write_text(env_path, text + "\n" if text else "")
