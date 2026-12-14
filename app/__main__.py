"""Application entrypoint for the desktop UI."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QObject, Signal, Slot, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QMessageBox

from app import backups, database, paths
from app.context import AppContext
from app.credentials import load_into_environment
from app.logging_setup import (
    StreamToLogger,
    get_logger,
    install_exception_hooks,
    log_file,
    setup_logging,
)
from app.main_window import MainWindow
from app.settings import AppSettings
from app.single_instance import SingleInstance
from app.theme import apply_theme
from app.version import APP_NAME, __version__


class CrashReporter(QObject):
    """Bridge a crash from any thread to a dialog on the GUI thread."""

    crashed = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.crashed.connect(self._show)

    def report(self, title: str, details: str) -> None:
        self.crashed.emit(title, details)

    @Slot(str, str)
    def _show(self, title: str, details: str) -> None:
        lines = [line for line in details.strip().splitlines() if line.strip()]
        summary = lines[-1] if lines else "Unknown error"
        QMessageBox.critical(
            None,
            title,
            f"{summary}\n\nDetails were written to:\n{log_file()}",
        )


def _qt_message_handler(mode, context, message: str) -> None:
    logger = get_logger("qt")
    name = getattr(mode, "name", str(mode)).lower()
    if "critical" in name or "fatal" in name or "error" in name:
        logger.error(message)
    elif "warning" in name:
        logger.warning(message)
    else:
        logger.debug(message)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    setup_logging()
    install_exception_hooks()
    if getattr(sys, "frozen", False):
        root_logger = get_logger()
        sys.stdout = StreamToLogger(root_logger, logging.INFO)
        sys.stderr = StreamToLogger(root_logger, logging.ERROR)
    qInstallMessageHandler(_qt_message_handler)

    try:
        from dotenv import load_dotenv

        load_dotenv(paths.env_file_path())
    except Exception:
        # dotenv is optional; environment variables may already be set.
        pass
    loaded = load_into_environment()
    if loaded:
        get_logger("app").info("Loaded %d credential(s) from secure storage", len(loaded))

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JobApplyBot")  # type: ignore[attr-defined]
        except Exception:
            pass

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("JobApplyBot")

    guard = SingleInstance()
    if not guard.try_acquire():
        return 0

    reporter = CrashReporter()
    install_exception_hooks(reporter.report)

    paths.ensure_app_data_dir()
    history_backup = backups.backup_database_file(paths.history_db_path(), "history")
    if history_backup:
        get_logger("app").info("History backup: %s", history_backup)
    history = database.init_history_db(paths.history_db_path())
    recovered = database.recover_orphaned_runs(history)
    if recovered:
        get_logger("app").warning("Marked %d interrupted run(s) as failed", recovered)
    try:
        settings = AppSettings.load(history)
        apps_backup = backups.backup_database_file(settings.db_path, "applications")
        if apps_backup:
            get_logger("app").info("Applications backup: %s", apps_backup)
        apply_theme(app, settings.theme)
        context = AppContext(settings, history)
        window = MainWindow(context)

        def raise_window() -> None:
            window.showNormal()
            window.raise_()
            window.activateWindow()

        guard.activated.connect(raise_window)
        window.show()
        from app.widgets.first_run import FirstRunDialog

        if database.get_setting(history, "app.onboarded") is None:
            FirstRunDialog(context, window).exec()
        from app.validation import validate_config

        window.set_configuration_issues(validate_config(context.settings))
        get_logger("app").info("Started %s %s", APP_NAME, __version__)
        return app.exec()
    finally:
        get_logger("app").info("Exited %s %s", APP_NAME, __version__)
        guard.close()
        history.close()


if __name__ == "__main__":
    raise SystemExit(main())
