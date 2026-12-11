"""Root launcher for the desktop UI (used by PyInstaller)."""

from __future__ import annotations

from app.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
