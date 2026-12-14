"""Application entrypoint for the desktop UI."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from app import database, paths
from app.context import AppContext
from app.main_window import MainWindow
from app.settings import AppSettings
from app.theme import apply_theme
from app.version import APP_NAME, __version__


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    try:
        from dotenv import load_dotenv

        load_dotenv(paths.env_file_path())
    except Exception:
        # dotenv is optional; environment variables may already be set.
        pass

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

    paths.ensure_app_data_dir()
    history = database.init_history_db(paths.history_db_path())
    try:
        settings = AppSettings.load(history)
        apply_theme(app, settings.theme)
        context = AppContext(settings, history)
        window = MainWindow(context)
        window.show()
        return app.exec()
    finally:
        history.close()


if __name__ == "__main__":
    raise SystemExit(main())
