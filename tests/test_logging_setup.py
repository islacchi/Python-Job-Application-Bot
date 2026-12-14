"""Tests for rotating logging and crash hooks."""

from __future__ import annotations

import logging
import sys

from app import logging_setup


def _reset_logger():
    logger = logging.getLogger(logging_setup.LOGGER_NAME)
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


def test_setup_logging_writes_rotating_file(tmp_path, monkeypatch):
    _reset_logger()
    try:
        logger = logging_setup.setup_logging(tmp_path)
        logging_setup.get_logger("test").info("hello world")
        for handler in logger.handlers:
            handler.flush()
        content = (tmp_path / logging_setup.LOG_FILENAME).read_text(encoding="utf-8")
        assert "hello world" in content
        assert "[test]" in content or "jobapplybot.test" in content

        # Calling again does not attach a second handler.
        logging_setup.setup_logging(tmp_path)
        assert len(logger.handlers) == 1
    finally:
        _reset_logger()


def test_exception_hook_logs_and_displays(tmp_path):
    _reset_logger()
    shown = []
    original_hook = sys.excepthook
    try:
        logging_setup.setup_logging(tmp_path)
        logging_setup.install_exception_hooks(lambda title, details: shown.append((title, details)))
        try:
            raise ValueError("boom")
        except ValueError:
            exc_type, exc_value, exc_tb = sys.exc_info()
            sys.excepthook(exc_type, exc_value, exc_tb)

        assert shown and shown[0][0] == "Unexpected error"
        assert "ValueError: boom" in shown[0][1]
        for handler in logging.getLogger(logging_setup.LOGGER_NAME).handlers:
            handler.flush()
        content = (tmp_path / logging_setup.LOG_FILENAME).read_text(encoding="utf-8")
        assert "ValueError: boom" in content
    finally:
        sys.excepthook = original_hook
        _reset_logger()


def test_stream_to_logger(caplog):
    logger = logging.getLogger("stream-test")
    stream = logging_setup.StreamToLogger(logger, logging.WARNING)
    with caplog.at_level(logging.WARNING, logger="stream-test"):
        stream.write("line one\n")
        stream.write("   \n")
    assert "line one" in caplog.text
    assert caplog.text.count("line one") == 1


def test_log_directory_uses_app_data(monkeypatch, tmp_path):
    from app import paths

    monkeypatch.setattr(paths, "app_data_dir", lambda: tmp_path)
    assert logging_setup.log_file() == tmp_path / "logs" / logging_setup.LOG_FILENAME
