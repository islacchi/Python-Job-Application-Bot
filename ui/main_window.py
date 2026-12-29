"""Main window shell: sidebar navigation, shared state and global actions."""

from __future__ import annotations

import html
from threading import Event

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import auto_update, database, paths, updates
from app.context import AppContext
from app.scheduler import RunScheduler
from app.validation import Issue, validate_config
from app.version import APP_NAME, __version__
from app.widgets.schedule_dialog import ScheduleDialog
from app.widgets.update_dialog import UpdateDialog
from app.workers import TaskWorker
from src.db import count_follow_ups_due
from ui.app_state import AppState
from ui.pages.activity import ActivityPage
from ui.pages.campaign import CampaignPage
from ui.pages.dashboard import DashboardPage
from ui.pages.jobs import JobsPage
from ui.pages.profile import ProfilePage
from ui.pages.settings import SettingsPage
from ui.pages.tracker import TrackerPage

GEOMETRY_KEY = "main.geometry"
TAB_INDEX_KEY = "ui.tab_index"
PAGE_KEY = "ui.page"

# Sidebar order also defines the Ctrl+1..7 shortcuts.
PAGE_SPECS = [
    ("dashboard", "Dashboard", "Overview, setup checklist and quick start"),
    ("profile", "Profile", "Resume PDF and extracted text"),
    ("jobs", "Jobs", "Import, edit and export the jobs CSV"),
    ("campaign", "Campaign", "Configure a run and follow it live"),
    ("tracker", "Tracker", "Applications, replies and follow-ups"),
    ("activity", "Activity", "Scheduled and past runs"),
    ("settings", "Settings", "Accounts, defaults, suppression and data"),
]

# Legacy tab labels mapped onto the new pages for compatibility helpers.
LEGACY_TABS = [
    ("Resume", "profile"),
    ("Jobs", "jobs"),
    ("Run", "campaign"),
    ("History", "tracker"),
    ("Settings", "settings"),
]
LEGACY_INDEX_TO_PAGE = {
    0: "profile",
    1: "jobs",
    2: "campaign",
    3: "tracker",
    4: "settings",
}
PAGE_TO_LEGACY_INDEX = {
    "profile": 0,
    "jobs": 1,
    "campaign": 2,
    "tracker": 3,
    "activity": 3,
    "settings": 4,
}


class _LegacyTabsFacade:
    """Presents the sidebar pages through the old ``QTabWidget``-style API."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window

    def count(self) -> int:
        return len(LEGACY_TABS)

    def tabText(self, index: int) -> str:  # noqa: N802 - Qt API
        if 0 <= index < len(LEGACY_TABS):
            return LEGACY_TABS[index][0]
        return ""

    def tabToolTip(self, index: int) -> str:  # noqa: N802 - Qt API
        key = self._key_for_index(index)
        if key is None:
            return ""
        page = self._window.page(key)
        tip = next((t for k, _n, t in PAGE_SPECS if k == key), "")
        return page.toolTip() or tip

    def setTabToolTip(self, index: int, text: str) -> None:  # noqa: N802 - Qt API
        key = self._key_for_index(index)
        if key is not None:
            self._window.page(key).setToolTip(text or "")

    def currentIndex(self) -> int:  # noqa: N802 - Qt API
        return PAGE_TO_LEGACY_INDEX.get(self._window.current_key(), -1)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - Qt API
        key = LEGACY_INDEX_TO_PAGE.get(index)
        if key is not None:
            self._window.navigate(key)

    def currentWidget(self) -> QWidget:  # noqa: N802 - Qt API
        return self._window.current_page()

    def widget(self, index: int) -> QWidget | None:  # noqa: N802 - Qt API
        key = self._key_for_index(index)
        return self._window.page(key) if key is not None else None

    @staticmethod
    def _key_for_index(index: int) -> str | None:
        if 0 <= index < len(LEGACY_TABS):
            return LEGACY_TABS[index][1]
        return None


class _LegacyRunsTable:
    """QTableWidget-like view over the Activity page's runs tree."""

    def __init__(self, page: ActivityPage) -> None:
        self._page = page

    def selectRow(self, row: int) -> None:  # noqa: N802 - legacy API
        tree = self._page.runs_tree
        item = tree.topLevelItem(int(row))
        if item is not None:
            tree.setCurrentItem(item)

    def rowCount(self) -> int:  # noqa: N802 - legacy API
        return self._page.runs_tree.topLevelItemCount()


class _LegacyRunItemsTable:
    """QTableWidget-like view over the expanded items of the selected run."""

    def __init__(self, page: ActivityPage) -> None:
        self._page = page

    def _parent_item(self):
        item = self._page.runs_tree.currentItem()
        if item is None:
            return None
        return item if item.parent() is None else item.parent()

    def rowCount(self) -> int:  # noqa: N802 - legacy API
        parent = self._parent_item()
        return parent.childCount() if parent is not None else 0

    def selectRow(self, row: int) -> None:  # noqa: N802 - legacy API
        tree = self._page.runs_tree
        parent = self._parent_item()
        if parent is None:
            return
        if parent.childCount() == 0:
            self._page._load_run_children(parent)
        child = parent.child(int(row))
        if child is not None:
            tree.setCurrentItem(child)


class _HistoryFacade:
    """Combines Tracker and Activity so legacy History-style access still works."""

    def __init__(self, tracker: TrackerPage, activity: ActivityPage) -> None:
        self._tracker = tracker
        self._activity = activity
        self._runs_table = _LegacyRunsTable(activity)
        self._run_items_table = _LegacyRunItemsTable(activity)

    @property
    def runs_table(self) -> _LegacyRunsTable:
        return self._runs_table

    @property
    def run_items_table(self) -> _LegacyRunItemsTable:
        return self._run_items_table

    def refresh_schedules(self) -> None:
        self._activity.refresh_schedules()

    def __getattr__(self, name: str):
        for target in (self._tracker, self._activity):
            if hasattr(target, name):
                return getattr(target, name)
        raise AttributeError(name)


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.state = AppState(context, self)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setWindowIcon(QIcon(str(paths.resource_path("assets/icon.ico"))))
        self.resize(1120, 780)
        self.setMinimumSize(860, 560)

        self._pages: dict[str, QWidget] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._current_key = "dashboard"
        self._update_worker: TaskWorker | None = None
        self._update_download_worker: TaskWorker | None = None

        self._build_central()
        self._build_menu()
        self._build_status_bar()
        self._restore_state()
        self._connect_state()
        self.refresh_follow_ups()

        # Compatibility views for code/tests written against the legacy shell.
        self.resume_tab: ProfilePage = self.profile_page
        self.jobs_tab: JobsPage = self.jobs_page
        self.run_tab: CampaignPage = self.campaign_page
        self.history_tab: _HistoryFacade = _HistoryFacade(self.tracker_page, self.activity_page)
        self.settings_tab: SettingsPage = self.settings_page
        self.tabs = _LegacyTabsFacade(self)

        self.scheduler = RunScheduler(
            self.context.history,
            can_start=lambda: not self.campaign_page.is_running(),
            start=self.campaign_page.start_from_options,
            parent=self,
        )
        self.scheduler.changed.connect(self._on_scheduler_changed)
        self.scheduler.started.connect(self._on_scheduled_started)
        self.scheduler.missed.connect(self._on_scheduled_missed)
        QTimer.singleShot(1500, self.scheduler.check)

        self._update_activity_text()
        self.check_for_updates()

    # -- UI construction --------------------------------------------------
    def _build_central(self) -> None:
        root = QWidget(self)
        root.setObjectName("AppRoot")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = QFrame(root)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(212)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 16, 12, 12)
        side_layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(2, 0, 2, 0)
        brand_row.setSpacing(10)
        brand_icon = QLabel("J", sidebar)
        brand_icon.setObjectName("BrandIcon")
        brand_icon.setFixedSize(30, 30)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setAccessibleName("Job Apply Bot")
        brand_row.addWidget(brand_icon)
        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)
        brand_title = QLabel(APP_NAME, sidebar)
        brand_title.setObjectName("BrandTitle")
        brand_meta = QLabel(f"v{__version__}", sidebar)
        brand_meta.setObjectName("BrandMeta")
        brand_text.addWidget(brand_title)
        brand_text.addWidget(brand_meta)
        brand_row.addLayout(brand_text, 1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(14)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for index, (key, title, tip) in enumerate(PAGE_SPECS):
            button = QPushButton(title, sidebar)
            button.setProperty("nav", True)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setToolTip(f"{tip} (Ctrl+{index + 1})")
            button.setAccessibleName(f"Go to {title} (Ctrl+{index + 1})")
            button.setObjectName(f"nav_{key}")
            button.clicked.connect(lambda checked=False, k=key: self.navigate(k))
            self._nav_group.addButton(button)
            self._nav_buttons[key] = button
            side_layout.addWidget(button)

        side_layout.addStretch(1)
        hint = QLabel("Ctrl+1…7 to switch pages\nCtrl+Enter to start a campaign", sidebar)
        hint.setProperty("role", "meta")
        hint.setWordWrap(True)
        side_layout.addWidget(hint)
        layout.addWidget(sidebar)

        self.stack = QStackedWidget(root)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        # Pages -----------------------------------------------------------
        dashboard = DashboardPage(self.state, self.stack)
        profile = ProfilePage(self.state, self.stack)
        jobs = JobsPage(self.state, self.stack)
        campaign = CampaignPage(self.state, self.stack)
        tracker = TrackerPage(self.state, self.stack)
        activity = ActivityPage(self.state, self.stack)
        settings = SettingsPage(self.state, self.stack)
        for key, page in (
            ("dashboard", dashboard),
            ("profile", profile),
            ("jobs", jobs),
            ("campaign", campaign),
            ("tracker", tracker),
            ("activity", activity),
            ("settings", settings),
        ):
            self._pages[key] = page
            self.stack.addWidget(page)
        self.dashboard_page: DashboardPage = dashboard
        self.profile_page: ProfilePage = profile
        self.jobs_page: JobsPage = jobs
        self.campaign_page: CampaignPage = campaign
        self.tracker_page: TrackerPage = tracker
        self.activity_page: ActivityPage = activity
        self.settings_page: SettingsPage = settings

        # Page signal wiring ----------------------------------------------
        dashboard.navigateRequested.connect(self.navigate)
        dashboard.startRequested.connect(self._start_campaign_from_dashboard)
        campaign.navigateRequested.connect(self.navigate)
        campaign.scheduleRequested.connect(self._schedule_run)
        tracker.navigateRequested.connect(self.navigate)
        activity.navigateRequested.connect(self.navigate)
        activity.reuseRequested.connect(self._reuse_run)

        self.navigate("dashboard")

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        open_action = QAction("&Open jobs CSV…", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.setStatusTip("Load a jobs CSV into the Jobs page")
        open_action.triggered.connect(self._open_jobs_csv)
        file_menu.addAction(open_action)

        save_action = QAction("&Save jobs CSV", self)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.setStatusTip("Save the Jobs page table back to CSV")
        save_action.triggered.connect(self._save_jobs_csv)
        file_menu.addAction(save_action)
        file_menu.addSeparator()

        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        run_menu = self.menuBar().addMenu("&Run")
        start_action = QAction("&Start campaign", self)
        start_action.setShortcut(QKeySequence("Ctrl+R"))
        start_action.setStatusTip("Start the configured campaign in the background")
        start_action.triggered.connect(self.campaign_page.start_run)
        run_menu.addAction(start_action)

        stop_action = QAction("S&top campaign", self)
        stop_action.setShortcut(QKeySequence("Ctrl+."))
        stop_action.setStatusTip("Stop after the current job")
        stop_action.triggered.connect(self.campaign_page.stop_run)
        run_menu.addAction(stop_action)

        run_menu.addSeparator()
        start_any_action = QAction("Start campaign from any page", self)
        start_any_action.setShortcuts(
            [QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")]
        )
        start_any_action.setStatusTip("Open Campaign and start the batch (Ctrl+Enter)")
        start_any_action.triggered.connect(self._start_campaign_shortcut)
        run_menu.addAction(start_any_action)

        view_menu = self.menuBar().addMenu("&View")
        for index, (key, title, tip) in enumerate(PAGE_SPECS):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(f"Ctrl+{index + 1}"))
            action.setStatusTip(tip)
            action.triggered.connect(lambda checked=False, k=key: self.navigate(k))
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

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        self.activity_label = QLabel("Idle", self)
        self.activity_label.setObjectName("ActivityLabel")
        self.activity_label.setAccessibleName("Current activity")
        bar.addWidget(self.activity_label)

        self.update_label = QLabel(self)
        self.update_label.setOpenExternalLinks(True)
        self.update_label.setVisible(False)
        bar.addPermanentWidget(self.update_label)

        self.follow_up_label = QLabel(self)
        self.follow_up_label.setProperty("muted", True)
        self.follow_up_label.setVisible(False)
        bar.addPermanentWidget(self.follow_up_label)

        self.mode_label = QLabel(self._mode_text(), self)
        self.mode_label.setProperty("muted", True)
        self.mode_label.setToolTip(str(paths.history_db_path()))
        bar.addPermanentWidget(self.mode_label)

    def _connect_state(self) -> None:
        self.state.settingChanged.connect(self._on_context_setting_changed)
        self.state.dataChanged.connect(self.refresh_follow_ups)
        self.state.runStateChanged.connect(self._update_activity_text)

    # -- navigation -------------------------------------------------------
    def page(self, key: str) -> QWidget:
        return self._pages[key]

    def current_key(self) -> str:
        return self._current_key

    def current_page(self) -> QWidget:
        current = self.stack.currentWidget()
        if current is not None:
            return current
        return self._pages[self._current_key]

    def navigate(self, key: str) -> None:
        if key not in self._pages:
            return
        page = self._pages[key]
        self.stack.setCurrentWidget(page)
        self._current_key = key
        button = self._nav_buttons.get(key)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        if key in {"dashboard", "campaign", "tracker", "activity", "settings"}:
            refresher = getattr(page, "refresh", None)
            if callable(refresher):
                refresher()

    def _open_jobs_csv(self) -> None:
        self.navigate("jobs")
        self.jobs_page.open_csv()

    def _save_jobs_csv(self) -> None:
        self.navigate("jobs")
        self.jobs_page.export_csv()

    def _start_campaign_from_dashboard(self) -> None:
        self.navigate("campaign")
        self.campaign_page.start_run()

    def _start_campaign_shortcut(self) -> None:
        self._start_campaign_from_dashboard()

    def _reuse_run(self, run: object) -> None:
        if isinstance(run, dict):
            self.campaign_page.apply_run_config(run)
        self.navigate("campaign")

    # -- scheduler --------------------------------------------------------
    def _schedule_run(self, options) -> None:
        dialog = ScheduleDialog(self)
        if not dialog.exec():
            return
        run_at = dialog.selected_datetime()
        self.scheduler.schedule(options, run_at)
        self._on_scheduler_changed()
        self.statusBar().showMessage(
            f"Run scheduled for {run_at:%Y-%m-%d %H:%M}.", 10000
        )

    def _on_scheduler_changed(self) -> None:
        self.activity_page.refresh_schedules()
        self.dashboard_page.refresh()

    def _on_scheduled_started(self, row) -> None:
        self.statusBar().showMessage("Scheduled run started.", 10000)
        self.activity_page.refresh_schedules()
        self.dashboard_page.refresh()

    def _on_scheduled_missed(self, row) -> None:
        error = row.get("error") if isinstance(row, dict) else None
        self.statusBar().showMessage(
            "A scheduled run was missed" + (f": {error}" if error else "."), 15000
        )
        self.activity_page.refresh_schedules()
        self.dashboard_page.refresh()

    # -- status bar -------------------------------------------------------
    def _update_activity_text(self) -> None:
        self.activity_label.setText(self.state.activity_text())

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

    def _open_data_folder(self) -> None:
        folder = paths.ensure_app_data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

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
        page_key = database.get_setting(self.context.history, PAGE_KEY)
        if not page_key:
            legacy = database.get_setting(self.context.history, TAB_INDEX_KEY)
            if legacy is not None:
                try:
                    page_key = LEGACY_INDEX_TO_PAGE.get(int(legacy))
                except (TypeError, ValueError):
                    page_key = None
        if page_key in self._pages:
            self.navigate(str(page_key))
        else:
            self.navigate("dashboard")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        self.scheduler.stop()
        database.save_window_state(
            self.context.history, GEOMETRY_KEY, bytes(self.saveGeometry().data())
        )
        database.set_setting(self.context.history, PAGE_KEY, self._current_key)
        legacy_index = PAGE_TO_LEGACY_INDEX.get(self._current_key)
        if legacy_index is not None:
            database.set_setting(
                self.context.history, TAB_INDEX_KEY, str(legacy_index)
            )
        self.state.close()
        super().closeEvent(event)


__all__ = [
    "GEOMETRY_KEY",
    "LEGACY_TABS",
    "MainWindow",
    "PAGE_KEY",
    "PAGE_SPECS",
    "TAB_INDEX_KEY",
]
