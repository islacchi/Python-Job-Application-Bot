"""Settings tab: paths, appearance, credentials and environment info."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QThreadPool, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import credentials as credentials_store
from app import database, paths
from app.context import AppContext
from app.envfile import update_env_file
from app.settings import AppSettings
from app.theme import apply_theme
from app.workers import TaskWorker
from src.gmail_api import connect as connect_gmail
from src.gmail_api import disconnect as disconnect_gmail
from src.llm_matcher import RECOMMENDED_MODEL
from src.mailer import check_gmail_login


class SettingsTab(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._build_ui()
        self._connect()
        self._refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)

        self.inner = QTabWidget()
        self.inner.addTab(self._build_general_page(), "General")
        self.inner.addTab(self._build_credentials_page(), "Credentials")
        self.inner.addTab(self._build_gmail_api_page(), "Gmail API")
        self.inner.addTab(self._build_environment_page(), "Environment")
        outer.addWidget(self.inner, 1)

        self.status_label = QLabel("Settings are stored in the history database.")
        self.status_label.setProperty("muted", True)
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

    @staticmethod
    def _page_layout(page: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)
        return layout

    @staticmethod
    def _form(group: QGroupBox) -> QFormLayout:
        form = QFormLayout(group)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        return form

    def _build_general_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)

        paths_group = QGroupBox("Files and database")
        form = self._form(paths_group)
        self.resume_edit = QLineEdit()
        self.resume_btn = QPushButton("Browse…")
        form.addRow("Resume PDF:", self._with_button(self.resume_edit, self.resume_btn))
        self.csv_edit = QLineEdit()
        self.csv_btn = QPushButton("Browse…")
        form.addRow("Jobs CSV:", self._with_button(self.csv_edit, self.csv_btn))
        self.db_edit = QLineEdit()
        self.db_btn = QPushButton("Browse…")
        form.addRow("Applications DB:", self._with_button(self.db_edit, self.db_btn))
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText(RECOMMENDED_MODEL)
        form.addRow("Gemini model:", self.model_edit)
        self.score_spin = QSpinBox()
        self.score_spin.setRange(1, 100)
        form.addRow("Minimum fit score:", self.score_spin)
        layout.addWidget(paths_group)

        appearance_group = QGroupBox("Appearance")
        appearance_form = self._form(appearance_group)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.addItem("Light", "light")
        appearance_form.addRow("Theme:", self.theme_combo)
        layout.addWidget(appearance_group)

        self.save_btn = QPushButton("Save settings")
        self.save_btn.setProperty("accent", True)
        self.reset_btn = QPushButton("Restore defaults")
        layout.addWidget(self._button_row(self.save_btn, self.reset_btn))
        layout.addStretch(1)
        return page

    def _build_credentials_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)

        credentials_group = QGroupBox("Credentials (.env)")
        form = self._form(credentials_group)
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("GEMINI_API_KEY")
        form.addRow("Gemini API key:", self.api_key_edit)
        self.gmail_edit = QLineEdit()
        self.gmail_edit.setPlaceholderText("you@gmail.com")
        form.addRow("Gmail address:", self.gmail_edit)
        self.gmail_password_edit = QLineEdit()
        self.gmail_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gmail_password_edit.setPlaceholderText("Gmail App Password")
        form.addRow("Gmail app password:", self.gmail_password_edit)
        self.credential_storage_label = QLabel()
        self.credential_storage_label.setWordWrap(True)
        self.credential_storage_label.setProperty("muted", True)
        form.addRow("Storage:", self.credential_storage_label)
        self.env_path_label = QLabel()
        self.env_path_label.setProperty("muted", True)
        self.env_path_label.setWordWrap(True)
        form.addRow("Env file:", self.env_path_label)

        self.save_credentials_btn = QPushButton("Save credentials to .env")
        self.test_mail_btn = QPushButton("Test Gmail login")
        self.test_mail_btn.setToolTip("Connect to Gmail SMTP and log in without sending an email")
        self.open_env_btn = QPushButton("Open .env folder")
        form.addRow(
            "", self._button_row(self.save_credentials_btn, self.test_mail_btn, self.open_env_btn)
        )
        layout.addWidget(credentials_group)
        layout.addStretch(1)
        return page

    def _build_gmail_api_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)

        api_group = QGroupBox("Gmail API (OAuth2)")
        form = self._form(api_group)
        self.client_secret_edit = QLineEdit()
        self.client_secret_edit.setPlaceholderText("Path to client_secret.json")
        self.client_secret_btn = QPushButton("Browse…")
        form.addRow(
            "Client secret JSON:",
            self._with_button(self.client_secret_edit, self.client_secret_btn),
        )
        self.gmail_status_label = QLabel("Not connected.")
        self.gmail_status_label.setWordWrap(True)
        form.addRow("Status:", self.gmail_status_label)

        self.gmail_connect_btn = QPushButton("Connect Gmail…")
        self.gmail_connect_btn.setProperty("accent", True)
        self.gmail_disconnect_btn = QPushButton("Disconnect")
        self.gmail_disconnect_btn.setProperty("danger", True)
        form.addRow(
            "", self._button_row(self.gmail_connect_btn, self.gmail_disconnect_btn)
        )

        api_help = QLabel(
            'Create an OAuth "Desktop app" client in the '
            '<a href="https://console.cloud.google.com/apis/credentials">Google Cloud Console</a> '
            "(enable the Gmail API), download the JSON and select it here. "
            "In Testing mode Google expires the token after 7 days; publish the app or use a "
            "Workspace internal consent screen for long-lived tokens."
        )
        api_help.setWordWrap(True)
        api_help.setOpenExternalLinks(True)
        api_help.setProperty("muted", True)
        form.addRow("", api_help)
        layout.addWidget(api_group)
        layout.addStretch(1)
        return page

    def _build_environment_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)

        env_group = QGroupBox("Environment")
        form = self._form(env_group)
        self.data_dir_label = QLabel()
        self.data_dir_label.setWordWrap(True)
        form.addRow("Data folder:", self.data_dir_label)
        self.history_db_label = QLabel()
        self.history_db_label.setWordWrap(True)
        form.addRow("History DB:", self.history_db_label)
        self.portable_label = QLabel()
        form.addRow("Portable mode:", self.portable_label)
        self.open_data_btn = QPushButton("Open data folder")
        form.addRow("", self._button_row(self.open_data_btn))
        layout.addWidget(env_group)
        layout.addStretch(1)
        return page

    @staticmethod
    def _with_button(edit: QLineEdit, button: QPushButton) -> QWidget:
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(88)
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(edit, 1)
        row.addWidget(button)
        return container

    @staticmethod
    def _button_row(*buttons: QPushButton) -> QWidget:
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for button in buttons:
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            row.addWidget(button)
        row.addStretch(1)
        return container

    def _connect(self) -> None:
        self.resume_btn.clicked.connect(
            lambda: self._browse(self.resume_edit, "PDF files (*.pdf)", open_file=True)
        )
        self.csv_btn.clicked.connect(
            lambda: self._browse(self.csv_edit, "CSV files (*.csv)", open_file=True)
        )
        self.db_btn.clicked.connect(
            lambda: self._browse(self.db_edit, "SQLite database (*.db)", open_file=False)
        )
        self.save_btn.clicked.connect(self._save_settings)
        self.reset_btn.clicked.connect(self._restore_defaults)
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        self.save_credentials_btn.clicked.connect(self._save_credentials)
        self.test_mail_btn.clicked.connect(self._test_gmail_login)
        self.open_env_btn.clicked.connect(self._open_env_folder)
        self.client_secret_btn.clicked.connect(self._browse_client_secret)
        self.gmail_connect_btn.clicked.connect(self._connect_gmail)
        self.gmail_disconnect_btn.clicked.connect(self._disconnect_gmail)
        self.open_data_btn.clicked.connect(self._open_data_folder)
        self.context.settingChanged.connect(self._on_setting_changed)

    # -- state ------------------------------------------------------------
    def _refresh(self) -> None:
        settings = self.context.settings
        self.resume_edit.setText(settings.resume_path)
        self.csv_edit.setText(settings.csv_path)
        self.db_edit.setText(settings.db_path)
        self.model_edit.setText(settings.model)
        self.score_spin.setValue(settings.min_score)
        self.theme_combo.blockSignals(True)
        index = self.theme_combo.findData(settings.theme)
        self.theme_combo.setCurrentIndex(index if index >= 0 else 0)
        self.theme_combo.blockSignals(False)

        self.api_key_edit.setText(os.environ.get("GEMINI_API_KEY", ""))
        self.gmail_edit.setText(os.environ.get("GMAIL_ADDRESS", ""))
        self.gmail_password_edit.setText(os.environ.get("GMAIL_APP_PASSWORD", ""))

        self.env_path_label.setText(str(paths.env_file_path()))
        backend = credentials_store.backend_name()
        self.credential_storage_label.setText(
            f"{backend} (API key and app password)"
            if backend
            else "Not available; credentials are stored in the .env file"
        )
        self.data_dir_label.setText(str(paths.app_data_dir()))
        self.history_db_label.setText(str(paths.history_db_path()))
        self.portable_label.setText("Yes" if paths.is_portable() else "No")
        self.client_secret_edit.setText(settings.gmail_client_secret)
        self._refresh_gmail_status()

    def _refresh_gmail_status(self) -> None:
        token = paths.gmail_token_path()
        account = database.get_setting(self.context.history, "gmail.account", "")
        if token.exists():
            self.gmail_status_label.setText(
                f"Connected{f' as {account}' if account else ''}. Token: {token}"
            )
        else:
            self.gmail_status_label.setText("Not connected.")
        self.gmail_disconnect_btn.setEnabled(token.exists())

    def _on_setting_changed(self, name: str) -> None:
        settings = self.context.settings
        mapping = {
            "resume_path": self.resume_edit,
            "csv_path": self.csv_edit,
            "db_path": self.db_edit,
            "model": self.model_edit,
        }
        if name in mapping:
            mapping[name].setText(str(getattr(settings, name)))
        elif name == "min_score":
            self.score_spin.setValue(settings.min_score)
        elif name == "theme":
            index = self.theme_combo.findData(settings.theme)
            if index >= 0 and index != self.theme_combo.currentIndex():
                self.theme_combo.blockSignals(True)
                self.theme_combo.setCurrentIndex(index)
                self.theme_combo.blockSignals(False)

    def _theme_changed(self) -> None:
        name = self.theme_combo.currentData() or "dark"
        self.context.update_setting("theme", name)
        apply_theme(QApplication.instance(), name)
        self.status_label.setText(f"{name.capitalize()} theme applied.")

    def _browse(self, target: QLineEdit, file_filter: str, open_file: bool) -> None:
        start = target.text().strip() or str(Path.home())
        if open_file:
            path, _ = QFileDialog.getOpenFileName(self, "Select file", start, file_filter)
        else:
            path, _ = QFileDialog.getSaveFileName(self, "Select database", start, file_filter)
        if path:
            target.setText(path)

    # -- actions ----------------------------------------------------------
    def _save_settings(self) -> None:
        resume = self.resume_edit.text().strip()
        csv_path = self.csv_edit.text().strip()
        db_path = self.db_edit.text().strip()
        if not resume or not csv_path or not db_path:
            QMessageBox.warning(self, "Settings", "Resume, jobs CSV and database paths are required.")
            return
        self.context.update_setting("resume_path", resume)
        self.context.update_setting("csv_path", csv_path)
        self.context.update_setting("db_path", db_path)
        self.context.update_setting("model", self.model_edit.text().strip())
        self.context.update_setting("min_score", int(self.score_spin.value()))
        self.status_label.setText("Settings saved.")

    def _restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self,
            "Restore defaults",
            "Reset paths, model, score and theme to their defaults? "
            "Nothing is saved until you press Save settings (the theme applies immediately).",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        defaults = AppSettings()
        self.resume_edit.setText(defaults.resume_path)
        self.csv_edit.setText(defaults.csv_path)
        self.db_edit.setText(defaults.db_path)
        self.model_edit.setText(defaults.model)
        self.score_spin.setValue(defaults.min_score)
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(defaults.theme))
        self.theme_combo.blockSignals(False)
        apply_theme(QApplication.instance(), defaults.theme)
        self.status_label.setText("Defaults loaded. Press Save settings to apply them.")

    def _save_credentials(self) -> None:
        updates = {
            "GEMINI_API_KEY": self.api_key_edit.text().strip(),
            "GMAIL_ADDRESS": self.gmail_edit.text().strip(),
            "GMAIL_APP_PASSWORD": self.gmail_password_edit.text().strip(),
        }
        env_path = paths.env_file_path()
        stored_securely = False
        if credentials_store.available():
            stored_securely = all(
                credentials_store.set_secret(name, updates[name])
                for name in credentials_store.SECRET_FIELDS
            )
        try:
            if stored_securely:
                # Secrets live in the OS keychain; keep only the address in .env.
                env_updates = {
                    "GEMINI_API_KEY": "",
                    "GMAIL_APP_PASSWORD": "",
                    "GMAIL_ADDRESS": updates["GMAIL_ADDRESS"],
                }
            else:
                env_updates = updates
            update_env_file(env_path, env_updates)
        except OSError as exc:
            QMessageBox.critical(self, "Credentials", f"Could not write {env_path}:\n{exc}")
            return
        for key, value in updates.items():
            if value:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)
        if stored_securely:
            backend = credentials_store.backend_name()
            self.status_label.setText(
                f"API key and app password saved to {backend}; address saved to {env_path}."
            )
        else:
            self.status_label.setText(f"Credentials saved to {env_path}.")

    def _open_data_folder(self) -> None:
        folder = paths.ensure_app_data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _open_env_folder(self) -> None:
        folder = paths.env_file_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _test_gmail_login(self) -> None:
        sender = self.gmail_edit.text().strip()
        password = self.gmail_password_edit.text().strip()
        if not sender or not password:
            QMessageBox.warning(
                self, "Gmail", "Enter the Gmail address and App Password first."
            )
            return
        self.test_mail_btn.setEnabled(False)
        self.status_label.setText("Testing Gmail SMTP login…")
        worker = TaskWorker(check_gmail_login, sender_email=sender, app_password=password)
        worker.signals.result.connect(self._on_mail_test_ok)
        worker.signals.error.connect(self._on_mail_test_error)
        worker.signals.finished.connect(lambda: self.test_mail_btn.setEnabled(True))
        QThreadPool.globalInstance().start(worker)

    def _on_mail_test_ok(self, _result: object) -> None:
        self.status_label.setText("Gmail login OK.")

    def _on_mail_test_error(self, message: str) -> None:
        self.status_label.setText("Gmail login failed.")
        QMessageBox.critical(self, "Gmail login failed", message)

    # -- Gmail API --------------------------------------------------------
    def _browse_client_secret(self) -> None:
        start = self.client_secret_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Select OAuth client secret", start, "JSON files (*.json)"
        )
        if path:
            self.client_secret_edit.setText(path)

    def _connect_gmail(self) -> None:
        secret = self.client_secret_edit.text().strip()
        if not secret or not Path(secret).exists():
            QMessageBox.warning(
                self, "Gmail API", "Choose the client_secret.json file from Google Cloud first."
            )
            return
        self.context.update_setting("gmail_client_secret", secret)
        self.gmail_connect_btn.setEnabled(False)
        self.gmail_disconnect_btn.setEnabled(False)
        self.status_label.setText("Waiting for Gmail consent in your browser…")
        worker = TaskWorker(connect_gmail, secret, str(paths.gmail_token_path()))
        worker.signals.result.connect(self._on_gmail_connected)
        worker.signals.error.connect(self._on_gmail_connect_error)
        worker.signals.finished.connect(self._on_gmail_connect_finished)
        QThreadPool.globalInstance().start(worker)

    def _on_gmail_connected(self, account: object) -> None:
        address = str(account or "")
        if address:
            database.set_setting(self.context.history, "gmail.account", address)
            if not (os.environ.get("GMAIL_ADDRESS") or "").strip():
                self.gmail_edit.setText(address)
                os.environ["GMAIL_ADDRESS"] = address
                update_env_file(paths.env_file_path(), {"GMAIL_ADDRESS": address})
            self.status_label.setText(f"Gmail connected as {address}.")
        else:
            self.status_label.setText("Gmail connected. Token saved.")
        self._refresh_gmail_status()

    def _on_gmail_connect_error(self, message: str) -> None:
        self.status_label.setText("Gmail connection failed.")
        QMessageBox.critical(self, "Gmail connection failed", message)

    def _on_gmail_connect_finished(self) -> None:
        self.gmail_connect_btn.setEnabled(True)
        self._refresh_gmail_status()

    def _disconnect_gmail(self) -> None:
        if not paths.gmail_token_path().exists():
            return
        answer = QMessageBox.question(
            self, "Disconnect Gmail", "Remove the saved Gmail API token?"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        disconnect_gmail(paths.gmail_token_path())
        database.delete_setting(self.context.history, "gmail.account")
        self._refresh_gmail_status()
        self.status_label.setText("Gmail API disconnected.")
