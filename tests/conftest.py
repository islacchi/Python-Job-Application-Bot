"""Shared pytest configuration."""

from __future__ import annotations

import os

# Qt must run offscreen in headless test environments.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
