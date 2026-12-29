"""Desktop shell entry point.

The redesigned window lives in :mod:`ui.main_window`; this module keeps the
historical import path working for the entrypoint and tests.
"""

from __future__ import annotations

from ui.main_window import (
    GEOMETRY_KEY,
    PAGE_KEY,
    TAB_INDEX_KEY,
    MainWindow,
)

__all__ = ["GEOMETRY_KEY", "MainWindow", "PAGE_KEY", "TAB_INDEX_KEY"]
