"""Rotating file logging and global exception hooks for the desktop app."""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

from app import paths

LOGGER_NAME = "jobapplybot"
LOG_FILENAME = "app.log"
MAX_BYTES = 2_000_000
BACKUP_COUNT = 5

Display = Callable[[str, str], None]


def log_directory() -> Path:
    return paths.app_data_dir() / "logs"


def log_file() -> Path:
    return log_directory() / LOG_FILENAME


def get_logger(name: str = "") -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)


def setup_logging(
    directory: str | Path | None = None, level: int = logging.INFO
) -> logging.Logger:
    """Attach a rotating file handler once and return the root app logger."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False
    if logger.handlers:
        return logger
    target = Path(directory) if directory is not None else log_directory()
    target.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        target / LOG_FILENAME,
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-8s [%(threadName)s] %(name)s: %(message)s"
        )
    )
    logger.addHandler(handler)
    return logger


_display: Optional[Display] = None


def _handle_exception(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    get_logger("crash").critical("Uncaught exception:\n%s", text)
    if _display is not None:
        try:
            _display("Unexpected error", text)
        except Exception:
            pass


def install_exception_hooks(display: Optional[Display] = None) -> None:
    """Log uncaught exceptions and optionally hand them to ``display``."""
    global _display
    _display = display
    sys.excepthook = _handle_exception

    def thread_hook(args) -> None:
        if args.exc_type is SystemExit:
            return
        _handle_exception(args.exc_type, args.exc_value, args.exc_traceback)

    threading.excepthook = thread_hook


class StreamToLogger:
    """File-like object forwarding writes to a logger (for windowed builds)."""

    def __init__(self, logger: logging.Logger, level: int = logging.INFO) -> None:
        self.logger = logger
        self.level = level

    def write(self, text: str) -> None:
        if text and text.strip():
            self.logger.log(self.level, text.rstrip())

    def flush(self) -> None:
        pass
