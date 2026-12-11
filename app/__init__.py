"""Desktop application package for job-apply-bot.

The desktop UI is built with PySide6 and reuses the pipeline in ``src``.
"""

from app.version import APP_NAME, APP_SLUG, __version__

__all__ = ["APP_NAME", "APP_SLUG", "__version__"]
