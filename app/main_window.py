"""Main window shell and navigation for the desktop app."""

from __future__ import annotations

import html
from threading import Event

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QTabWidget,
)

from app import auto_update, database, paths, updates
from app.context import AppContext
from app.scheduler import RunScheduler
from app.validation import Issue, validate_config
from app.version import APP_NAME, __version__
from app.widgets.history_tab import HistoryTab
from app.widgets.jobs_tab import JobsTab
from app.widgets.resume_tab import ResumeTab
from app.widgets.run_tab import RunTab
from app.widgets.schedule_dialog import ScheduleDialog
from app.widgets.settings_tab import SettingsTab
from app.widgets.update_dialog import UpdateDialog
from app.workers import TaskWorker
from src.db import count_follow_ups_due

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
        self.tabs.setTabToolTip(0, "Extract and preview text from your resume PDF")
        self.tabs.setTabToolTip(1, "Edit, filter and save the jobs CSV queue")
        self.tabs.setTabToolTip(2, "Configure and run the application batch")
        self.tabs.setTabToolTip(3, "Browse applications, drafts and past runs")
        self.tabs.setTabToolTip(4, "Paths, defaults, credentials and environment info")

        self._build_menu()
        self._restore_state()
        self.statusBar().showMessage(f"Data folder: {paths.app_data_dir()}")
        self.mode_label = QLabel(self._mode_text())
        self.mode_label.setProperty("muted", True)
        self.mode_label.setToolTip(str(paths.history_db_path()))
        self.statusBar().addPermanentWidget(self.mode_label)
        self.update_label = QLabel()
        self.update_label.setOpenExternalLinks(True)
        self.update_label.setVisible(False)
        self.statusBar().addPermanentWidget(self.update_label)
        self.follow_up_label = QLabel()
        self.follow_up_label.setProperty("muted", True)
        self.follow_up_label.setVisible(False)
        self.statusBar().addPermanentWidget(self.follow_up_label)
        self.refresh_follow_ups()
        self.context.runFinished.connect(self.refresh_follow_ups)
        self.context.settingChanged.connect(self._on_context_setting_changed)
        self._update_worker: TaskWorker | None = None
        self._update_download_worker: TaskWorker | None = None
        self.check_for_updates()

        self.scheduler = RunScheduler(
            self.context.history,
            can_start=lambda: not self.run_tab.is_running(),
            start=self.run_tab.start_from_options,
            parent=self,
        )
        self.run_tab.scheduleRequested.connect(self._schedule_run)
        self.scheduler.changed.connect(self.history_tab.refresh_schedules)
        self.scheduler.started.connect(self._on_scheduled_started)
        self.scheduler.missed.connect(self._on_scheduled_missed)
        QTimer.singleShot(1500, self.scheduler.check)

    def _schedule_run(self, options) -> None:
        dialog = ScheduleDialog(self)
        if not dialog.exec():
            return
        run_at = dialog.selected_datetime()
        self.scheduler.schedule(options, run_at)
        self.history_tab.refresh_schedules()
        self.statusBar().showMessage(
            f"Run scheduled for {run_at:%Y-%m-%d %H:%M}.", 10000
        )

    def _on_scheduled_started(self, row) -> None:
        self.statusBar().showMessage("Scheduled run started.", 10000)
        self.history_tab.refresh_schedules()

    def _on_scheduled_missed(self, row) -> None:
        error = row.get("error") if isinstance(row, dict) else None
        self.statusBar().showMessage(
            "A scheduled run was missed" + (f": {error}" if error else "."), 15000
        )
        self.history_tab.refresh_schedules()

    def _on_context_setting_changed(self, name: str) -> None:
        if name == "db_path":
            self.refresh_follow_ups()

    def refresh_follow_ups(self) -> None:
        try:
            due = count_follow_ups_due(self.context.applications())
        except Exception:  # noqa: BLE001 - never block the UI on a DB problem
            due = 0
        self.follow_up_label.setText(f"{due} follow-up(s) due")
        self.follow_up_label.setVisible(due > 0)

    @staticmethod
    def _mode_text() -> str:
        if paths.is_portable():
            mode = "Portable"
        elif paths.is_frozen():
            mode = "Installed"
        else:
            mode = "Development"
        return f"{mode} · v{__version__}"

    # -- menu -------------------------------------------------------------
    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        open_action = QAction("&Open jobs CSV…", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.setStatusTip("Load a jobs CSV into the Jobs tab")
        open_action.triggered.connect(self.jobs_tab.open_csv)
        file_menu.addAction(open_action)

        save_action = QAction("&Save jobs CSV", self)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.setStatusTip("Save the Jobs tab table back to CSV")
        save_action.triggered.connect(self.jobs_tab.save_csv)
        file_menu.addAction(save_action)
        file_menu.addSeparator()

        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        run_menu = self.menuBar().addMenu("&Run")
        start_action = QAction("&Start run", self)
        start_action.setShortcut(QKeySequence("Ctrl+R"))
        start_action.setStatusTip("Start the configured batch in the background")
        start_action.triggered.connect(self.run_tab.start_run)
        run_menu.addAction(start_action)

        stop_action = QAction("S&top run", self)
        stop_action.setShortcut(QKeySequence("Ctrl+."))
        stop_action.setStatusTip("Stop after the current job")
        stop_action.triggered.connect(self.run_tab.stop_run)
        run_menu.addAction(stop_action)

        view_menu = self.menuBar().addMenu("&View")
        for index in range(self.tabs.count()):
            title = self.tabs.tabText(index)
            action = QAction(title, self)
            action.setShortcut(QKeySequence(f"Ctrl+{index + 1}"))
            action.triggered.connect(
                lambda checked=False, tab_index=index: self.tabs.setCurrentIndex(tab_index)
            )
            view_menu.addAction(action)

        help_menu = self.menuBar().addMenu("&Help")
        data_action = QAction("Open data folder", self)
        data_action.triggered.connect(self._open_data_folder)
        help_menu.addAction(data_action)
        check_action = QAction("Check configuration", self)
        check_action.triggered.connect(self.check_configuration)
        help_menu.addAction(check_action)
        update_action = QAction("Check for updates", self)
        update_action.triggered.connect(lambda: self.check_for_updates(manual=True))
        help_menu.addAction(update_action)
        about_action = QAction("About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _open_data_folder(self) -> None:
        folder = paths.ensure_app_data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # -- configuration ----------------------------------------------------
    def set_configuration_issues(self, issues: list[Issue]) -> None:
        errors = [issue for issue in issues if issue.level == "error"]
        warnings = [issue for issue in issues if issue.level == "warning"]
        if errors:
            self.statusBar().showMessage(
                f"Configuration: {len(errors)} error(s), {len(warnings)} warning(s) "
                "— see Help → Check configuration"
            )
        elif warnings:
            self.statusBar().showMessage(
                f"Configuration: {len(warnings)} warning(s) "
                "— see Help → Check configuration"
            )

    def check_configuration(self) -> list[Issue]:
        issues = validate_config(self.context.settings)
        if not issues:
            QMessageBox.information(
                self, "Configuration", "Everything looks configured."
            )
        else:
            text = "\n".join(f"• {issue}" for issue in issues)
            QMessageBox.warning(
                self,
                "Configuration",
                f"{text}\n\nOpen Settings to fix these.",
            )
        self.set_configuration_issues(issues)
        return issues

    # -- updates ----------------------------------------------------------
    def check_for_updates(self, manual: bool = False) -> None:
        if self._update_worker is not None:
            if manual:
                self.statusBar().showMessage("An update check is already running…", 3000)
            return
        url = updates.update_url()
        if not url:
            if manual:
                QMessageBox.information(
                    self,
                    "Updates",
                    "Update checks are disabled.\n"
                    f"Set {updates.UPDATE_URL_ENV} to a manifest URL to enable them.",
                )
            return
        if manual:
            self.statusBar().showMessage("Checking for updates…")
        worker = TaskWorker(updates.check_for_update, url, strict=manual)
        worker.signals.result.connect(lambda info: self._on_update_result(info, manual))
        worker.signals.error.connect(lambda message: self._on_update_error(message, manual))
        worker.signals.finished.connect(self._on_update_finished)
        # Keep a reference until finished so queued signals are delivered.
        self._update_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_update_finished(self) -> None:
        self._update_worker = None

    def _on_update_error(self, message: str, manual: bool) -> None:
        if manual:
            QMessageBox.warning(self, "Updates", message)
        else:
            self.statusBar().showMessage("Update check failed.", 5000)

    def _on_update_result(self, info, manual: bool) -> None:
        if info is None:
            if manual:
                QMessageBox.information(
                    self, "Updates", f"{APP_NAME} {__version__} is up to date."
                )
            return
        if info.url:
            self.update_label.setText(
                f'<a href="{html.escape(info.url)}">'
                f"Update {html.escape(info.version)} available</a>"
            )
        else:
            self.update_label.setText(f"Update {html.escape(info.version)} available")
        self.update_label.setVisible(True)
        if manual or database.get_setting(
            self.context.history, "updates.last_notified"
        ) != info.version:
            database.set_setting(self.context.history, "updates.last_notified", info.version)
            self.statusBar().showMessage(f"{APP_NAME} {info.version} is available.", 10000)
        if manual:
            self._offer_update(info)
        elif self.context.settings.auto_install_updates:
            self._install_update(info)

    def _offer_update(self, info) -> None:
        can_install = auto_update.can_auto_update()
        reason = ""
        if not can_install:
            reason = (
                "Automatic install is only available in the installed Windows build. "
                "Use the release page for the portable or development copy."
            )
        elif auto_update.installer_asset(info) is None:
            can_install = False
            reason = "This release has no Windows installer attached."
        dialog = UpdateDialog(info, can_install, reason, self)
        dialog.exec()
        if dialog.choice == "install":
            self._install_update(info)
        elif dialog.choice == "open" and info.url:
            QDesktopServices.openUrl(QUrl(info.url))

    def _install_update(self, info) -> None:
        if self._update_download_worker is not None:
            self.statusBar().showMessage("An update download is already running…", 3000)
            return
        if not auto_update.can_auto_update():
            QMessageBox.information(
                self,
                "Update",
                "Automatic install is only available in the installed Windows build.",
            )
            return
        asset = auto_update.installer_asset(info)
        if asset is None:
            QMessageBox.information(
                self, "Update", "This release has no Windows installer attached."
            )
            return

        cancel = Event()
        progress = QProgressDialog("Downloading update…", "Cancel", 0, 100, self)
        progress.setWindowTitle("Update")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(cancel.set)

        worker: TaskWorker
        worker = TaskWorker(
            auto_update.download_update,
            info,
            asset,
            folder=auto_update.updates_dir(),
            on_progress=lambda done, total: worker.signals.progress.emit(done, total),
            cancel=cancel,
        )
        worker.signals.progress.connect(
            lambda done, total: self._on_download_progress(progress, done, total)
        )
        worker.signals.result.connect(
            lambda path: self._on_update_downloaded(progress, info, path)
        )
        worker.signals.error.connect(
            lambda message: self._on_update_download_error(progress, cancel, message)
        )
        worker.signals.finished.connect(self._on_update_download_finished)
        self._update_download_worker = worker
        progress.show()
        QThreadPool.globalInstance().start(worker)

    def _on_download_progress(self, progress: QProgressDialog, done: int, total: int) -> None:
        if total > 0:
            progress.setMaximum(total)
        progress.setValue(done)

    def _on_update_downloaded(self, progress: QProgressDialog, info, path) -> None:
        progress.close()
        answer = QMessageBox.question(
            self,
            "Update ready",
            f"The installer for {APP_NAME} {info.version} was downloaded and verified.\n\n"
            "Restart the app and install it now?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.statusBar().showMessage(f"Installer saved: {path}", 15000)
            return
        try:
            auto_update.launch_installer(path)
        except OSError as exc:
            QMessageBox.critical(self, "Update", f"Could not start the installer:\n{exc}")
            return
        application = QApplication.instance()
        if application is not None:
            application.quit()

    def _on_update_download_error(
        self, progress: QProgressDialog, cancel: Event, message: str
    ) -> None:
        progress.close()
        if cancel.is_set():
            self.statusBar().showMessage("Update download cancelled.", 5000)
            return
        QMessageBox.critical(self, "Update", message)

    def _on_update_download_finished(self) -> None:
        self._update_download_worker = None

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
        self.scheduler.stop()
        database.save_window_state(
            self.context.history, GEOMETRY_KEY, bytes(self.saveGeometry().data())
        )
        database.set_setting(self.context.history, TAB_INDEX_KEY, str(self.tabs.currentIndex()))
        self.context.close()
        super().closeEvent(event)
