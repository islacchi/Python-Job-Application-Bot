"""Main window shell and navigation for the desktop app."""

from __future__ import annotations

from PySide6.QtGui import QAction, QCloseEvent, QIcon, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMessageBox, QTabWidget

from app import database, paths
from app.context import AppContext
from app.version import APP_NAME, __version__
from app.widgets.history_tab import HistoryTab
from app.widgets.jobs_tab import JobsTab
from app.widgets.resume_tab import ResumeTab
from app.widgets.run_tab import RunTab
from app.widgets.settings_tab import SettingsTab

GEOMETRY_KEY = "main.geometry"
TAB_INDEX_KEY = "ui.tab_index"


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setWindowIcon(QIcon(str(paths.resource_path("assets/icon.ico"))))
        self.resize(1120, 780)
        self.setMinimumSize(860, 560)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.setCentralWidget(self.tabs)

        self.resume_tab = ResumeTab(context)
        self.jobs_tab = JobsTab(context)
        self.run_tab = RunTab(context)
        self.history_tab = HistoryTab(context)
        self.settings_tab = SettingsTab(context)
        self.tabs.addTab(self.resume_tab, "Resume")
        self.tabs.addTab(self.jobs_tab, "Jobs")
        self.tabs.addTab(self.run_tab, "Run")
        self.tabs.addTab(self.history_tab, "History")
        self.tabs.addTab(self.settings_tab, "Settings")

        self._build_menu()
        self._restore_state()
        self.statusBar().showMessage(f"Data folder: {paths.app_data_dir()}")

    # -- menu -------------------------------------------------------------
    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br><br>"
            "Evaluate jobs against your resume, draft tailored emails, "
            "and send applications from your desktop.<br><br>"
            f"Data folder: {paths.app_data_dir()}",
        )

    # -- state ------------------------------------------------------------
    def _restore_state(self) -> None:
        geometry = database.load_window_state(self.context.history, GEOMETRY_KEY)
        if geometry:
            self.restoreGeometry(geometry)
        index = database.get_setting(self.context.history, TAB_INDEX_KEY)
        if index is not None:
            try:
                self.tabs.setCurrentIndex(int(index))
            except (TypeError, ValueError):
                pass

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        database.save_window_state(self.context.history, GEOMETRY_KEY, self.saveGeometry())
        database.set_setting(self.context.history, TAB_INDEX_KEY, str(self.tabs.currentIndex()))
        self.context.close()
        super().closeEvent(event)
