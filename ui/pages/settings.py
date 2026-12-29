"""Settings page: accounts, defaults, suppression, appearance and data."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import credentials as credentials_store
from app import database, paths
from app.envfile import update_env_file
from app.settings import AppSettings
from app.version import APP_NAME, __version__
from app.workers import TaskWorker
from src.db import add_suppressed, list_suppressed, remove_suppressed
from src.gmail_api import connect as connect_gmail
from src.gmail_api import disconnect as disconnect_gmail
from src.llm_matcher import LENGTH_CHOICES, RECOMMENDED_MODEL, TONE_CHOICES
from src.mailer import check_gmail_login
from ui.app_state import AppState
from ui.theme import apply_theme
from ui.utils import format_timestamp
from ui.widgets import make_button, repolish
from ui.widgets.card import Card
from ui.widgets.empty_state import EmptyState
from ui.widgets.path_field import PathField
from ui.widgets.segmented import SegmentedControl

MODEL_CHOICES = [
    RECOMMENDED_MODEL,
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]

GMAIL_METHODS = [
    ("OAuth (recommended)", "oauth"),
    ("App password", "app_password"),
]

SECTION_TITLES = [
    "Accounts",
    "Defaults",
    "Suppression list",
    "Appearance",
    "Data & updates",
]


class SettingsPage(QWidget):
    """Single scrollable settings page with a left anchor list."""

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self._suppressed_rows: list[dict] = []
        self._section_cards: list[QWidget] = []
        self._build_ui()
        self._connect()
        self._refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(16)

        # -- left anchor list ----------------------------------------------
        self.anchor_list = QListWidget(self)
        self.anchor_list.setProperty("anchorList", True)
        self.anchor_list.setFixedWidth(190)
        self.anchor_list.setFrameShape(QFrame.Shape.NoFrame)
        self.anchor_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.anchor_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.anchor_list.setAccessibleName("Settings sections")
        self.anchor_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.anchor_list.addItems(SECTION_TITLES)
        outer.addWidget(self.anchor_list, 0, Qt.AlignmentFlag.AlignTop)

        # -- right scrollable content --------------------------------------
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)

        header = QVBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(2)
        title = QLabel("Settings", self)
        title.setProperty("role", "title")
        header.addWidget(title)
        subtitle = QLabel(
            "Manage accounts, campaign defaults, suppressed recipients and your data.",
            self,
        )
        subtitle.setProperty("role", "meta")
        subtitle.setWordWrap(True)
        header.addWidget(subtitle)
        right.addLayout(header)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setAccessibleName("Settings content")
        self.content = QWidget(self.scroll_area)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(16)

        self.accounts_card = self._build_accounts_card()
        self.defaults_card = self._build_defaults_card()
        self.suppression_card = self._build_suppression_card()
        self.appearance_card = self._build_appearance_card()
        self.data_card = self._build_data_card()
        for card in (
            self.accounts_card,
            self.defaults_card,
            self.suppression_card,
            self.appearance_card,
            self.data_card,
        ):
            self._section_cards.append(card)
            self.content_layout.addWidget(card)
        self.content_layout.addStretch(1)
        self.scroll_area.setWidget(self.content)
        right.addWidget(self.scroll_area, 1)

        self.status_label = QLabel("Changes apply as you make them.", self)
        self.status_label.setProperty("role", "meta")
        self.status_label.setWordWrap(True)
        right.addWidget(self.status_label)

        outer.addLayout(right, 1)

    def _field_block(
        self,
        parent: QWidget,
        caption: str,
        widget: QWidget,
        *,
        hint: str = "",
    ) -> QWidget:
        container = QWidget(parent)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        label = QLabel(caption, container)
        label.setProperty("fieldLabel", True)
        layout.addWidget(label)
        layout.addWidget(widget)
        if hint:
            hint_label = QLabel(hint, container)
            hint_label.setProperty("role", "meta")
            hint_label.setWordWrap(True)
            layout.addWidget(hint_label)
        return container

    def _build_accounts_card(self) -> Card:
        card = Card("Accounts", self.content)
        intro = QLabel(
            "Connect the services used for scoring, drafting and sending applications.",
            card.body,
        )
        intro.setProperty("role", "meta")
        intro.setWordWrap(True)
        card.add_widget(intro)

        # -- Gemini API key -------------------------------------------------
        self.api_key_edit = QLineEdit(card.body)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Paste your Gemini API key")
        self.api_key_edit.setAccessibleName("Gemini API key")
        self.show_key_btn = make_button(
            "Show",
            "ghost",
            tooltip="Show or hide the Gemini API key",
            accessible_name="Show Gemini API key",
        )
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setFixedWidth(72)
        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(8)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.show_key_btn)
        key_widget = QWidget(card.body)
        key_widget.setLayout(key_row)
        card.add_widget(
            self._field_block(
                card.body,
                "Gemini API key",
                key_widget,
                hint="Used for fit scoring and drafting emails.",
            )
        )

        # -- Gmail ----------------------------------------------------------
        gmail_title = QLabel("Gmail connection", card.body)
        gmail_title.setProperty("fieldLabel", True)
        card.add_widget(gmail_title)

        self.gmail_method_segmented = SegmentedControl(
            GMAIL_METHODS,
            card.body,
            accessible_name="Gmail connection method",
            current="oauth",
        )
        card.add_widget(self.gmail_method_segmented)

        # OAuth panel
        self.oauth_panel = QWidget(card.body)
        oauth_layout = QVBoxLayout(self.oauth_panel)
        oauth_layout.setContentsMargins(0, 0, 0, 0)
        oauth_layout.setSpacing(8)
        self.client_secret_edit = QLineEdit(self.oauth_panel)
        self.client_secret_edit.setPlaceholderText("Path to client_secret.json")
        self.client_secret_edit.setAccessibleName("OAuth client secret JSON path")
        self.client_secret_btn = make_button(
            "Browse…", "ghost", tooltip="Choose the OAuth client secret JSON file"
        )
        secret_row = QHBoxLayout()
        secret_row.setContentsMargins(0, 0, 0, 0)
        secret_row.setSpacing(8)
        secret_row.addWidget(self.client_secret_edit, 1)
        secret_row.addWidget(self.client_secret_btn)
        secret_widget = QWidget(self.oauth_panel)
        secret_widget.setLayout(secret_row)
        oauth_layout.addWidget(
            self._field_block(
                self.oauth_panel,
                "OAuth client secret JSON",
                secret_widget,
            )
        )
        api_help = QLabel(
            'Create an OAuth "Desktop app" client in the '
            '<a href="https://console.cloud.google.com/apis/credentials">Google Cloud Console</a> '
            "(enable the Gmail API), download the JSON and select it here. "
            "In Testing mode Google expires the token after 7 days; publish the app or use a "
            "Workspace internal consent screen for long-lived tokens.",
            self.oauth_panel,
        )
        api_help.setWordWrap(True)
        api_help.setOpenExternalLinks(True)
        api_help.setProperty("role", "meta")
        oauth_layout.addWidget(api_help)
        oauth_buttons = QHBoxLayout()
        oauth_buttons.setContentsMargins(0, 0, 0, 0)
        oauth_buttons.setSpacing(8)
        self.gmail_connect_btn = make_button(
            "Connect",
            "secondary",
            tooltip="Open the browser to authorize Gmail API access",
            accessible_name="Connect Gmail",
        )
        self.gmail_disconnect_btn = make_button(
            "Disconnect",
            "ghost",
            tooltip="Remove the saved Gmail API token",
            accessible_name="Disconnect Gmail",
        )
        self.gmail_disconnect_btn.setEnabled(False)
        oauth_buttons.addWidget(self.gmail_connect_btn)
        oauth_buttons.addWidget(self.gmail_disconnect_btn)
        oauth_buttons.addStretch(1)
        oauth_layout.addLayout(oauth_buttons)
        card.add_widget(self.oauth_panel)

        # App password panel
        self.app_password_panel = QWidget(card.body)
        app_layout = QVBoxLayout(self.app_password_panel)
        app_layout.setContentsMargins(0, 0, 0, 0)
        app_layout.setSpacing(8)
        self.gmail_edit = QLineEdit(self.app_password_panel)
        self.gmail_edit.setPlaceholderText("you@gmail.com")
        self.gmail_edit.setAccessibleName("Gmail address")
        self.gmail_password_edit = QLineEdit(self.app_password_panel)
        self.gmail_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gmail_password_edit.setPlaceholderText("16-character Gmail App Password")
        self.gmail_password_edit.setAccessibleName("Gmail app password")
        app_layout.addWidget(
            self._field_block(self.app_password_panel, "Gmail address", self.gmail_edit)
        )
        app_layout.addWidget(
            self._field_block(
                self.app_password_panel,
                "Gmail app password",
                self.gmail_password_edit,
                hint=(
                    "Requires 2-Step Verification. Create an App Password in your "
                    "Google Account security settings; used for SMTP sending and the "
                    "IMAP reply check."
                ),
            )
        )
        app_buttons = QHBoxLayout()
        app_buttons.setContentsMargins(0, 0, 0, 0)
        app_buttons.setSpacing(8)
        self.test_mail_btn = make_button(
            "Test login",
            "secondary",
            tooltip="Connect to Gmail SMTP and log in without sending an email",
            accessible_name="Test Gmail login",
        )
        app_buttons.addWidget(self.test_mail_btn)
        app_buttons.addStretch(1)
        app_layout.addLayout(app_buttons)
        card.add_widget(self.app_password_panel)

        # Single status line shared by both Gmail methods
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)
        status_caption = QLabel("Status:", card.body)
        status_caption.setProperty("fieldLabel", True)
        self.gmail_status_label = QLabel("Not connected.", card.body)
        self.gmail_status_label.setWordWrap(True)
        self.gmail_status_label.setProperty("role", "meta")
        self.gmail_status_label.setAccessibleName("Gmail connection status")
        status_row.addWidget(status_caption, 0, Qt.AlignmentFlag.AlignTop)
        status_row.addWidget(self.gmail_status_label, 1)
        card.add_layout(status_row)

        # -- storage note + save --------------------------------------------
        self.credential_storage_label = QLabel("", card.body)
        self.credential_storage_label.setWordWrap(True)
        self.credential_storage_label.setProperty("role", "meta")
        self.credential_storage_label.setAccessibleName("Credential storage")
        card.add_widget(self.credential_storage_label)

        self.env_path_field = PathField("", card.body, read_only=True)
        self.env_path_field.setAccessibleName("Credentials file")
        self.env_path_label = self.env_path_field
        card.add_widget(
            self._field_block(card.body, "Credentials file", self.env_path_field)
        )

        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.setSpacing(8)
        self.save_credentials_btn = make_button(
            "Save credentials",
            "primary",
            tooltip="Save the Gemini API key and Gmail credentials",
        )
        self.open_env_btn = make_button(
            "Open .env folder",
            "ghost",
            tooltip="Open the folder that holds the credentials file",
        )
        save_row.addWidget(self.save_credentials_btn)
        save_row.addWidget(self.open_env_btn)
        save_row.addStretch(1)
        card.add_layout(save_row)
        return card

    def _build_defaults_card(self) -> Card:
        card = Card("Defaults", self.content)
        intro = QLabel(
            "These defaults pre-fill the Campaign page and the fit-score threshold.",
            card.body,
        )
        intro.setProperty("role", "meta")
        intro.setWordWrap(True)
        card.add_widget(intro)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        self.model_edit = QComboBox(card.body)
        self.model_edit.setEditable(True)
        self.model_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model_edit.addItems(MODEL_CHOICES)
        self.model_edit.setAccessibleName("Default Gemini model")
        self.model_edit.setToolTip("Gemini model used for scoring and drafting")
        row.addWidget(
            self._field_block(card.body, "Gemini model", self.model_edit), 2
        )

        self.score_spin = QSpinBox(card.body)
        self.score_spin.setRange(1, 100)
        self.score_spin.setAccessibleName("Minimum fit score")
        self.score_spin.setToolTip("Jobs scoring below this value are skipped")
        row.addWidget(
            self._field_block(card.body, "Minimum fit score", self.score_spin), 1
        )
        card.add_layout(row)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(12)
        self.tone_combo = QComboBox(card.body)
        for key in TONE_CHOICES:
            self.tone_combo.addItem(key.title(), key)
        self.tone_combo.setAccessibleName("Default cover letter tone")
        row2.addWidget(
            self._field_block(card.body, "Cover letter tone", self.tone_combo), 1
        )

        self.length_combo = QComboBox(card.body)
        for key, words in LENGTH_CHOICES.items():
            self.length_combo.addItem(f"{key.title()} (~{words} words)", key)
        self.length_combo.setAccessibleName("Default cover letter length")
        row2.addWidget(
            self._field_block(card.body, "Cover letter length", self.length_combo), 1
        )
        card.add_layout(row2)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.save_settings_btn = make_button(
            "Save defaults",
            "secondary",
            tooltip="Persist the default model, score, tone and length",
        )
        self.reset_btn = make_button(
            "Restore defaults",
            "ghost",
            tooltip="Load the built-in default values into this card",
        )
        actions.addWidget(self.save_settings_btn)
        actions.addWidget(self.reset_btn)
        actions.addStretch(1)
        card.add_layout(actions)
        return card

    def _build_suppression_card(self) -> Card:
        card = Card("Suppression list", self.content)
        intro = QLabel(
            "These addresses are skipped in every run, before any evaluation or email. "
            "Use this for companies you never want to contact again.",
            card.body,
        )
        intro.setProperty("role", "meta")
        intro.setWordWrap(True)
        card.add_widget(intro)

        add_row = QHBoxLayout()
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(8)
        self.suppress_email_edit = QLineEdit(card.body)
        self.suppress_email_edit.setPlaceholderText("hr@company.com")
        self.suppress_email_edit.setAccessibleName("Recipient email to suppress")
        self.suppress_reason_edit = QLineEdit(card.body)
        self.suppress_reason_edit.setPlaceholderText("Reason (optional)")
        self.suppress_reason_edit.setAccessibleName("Suppression reason")
        self.suppress_add_btn = make_button(
            "Add", "secondary", tooltip="Add this address to the suppression list"
        )
        add_row.addWidget(self.suppress_email_edit, 1)
        add_row.addWidget(self.suppress_reason_edit, 1)
        add_row.addWidget(self.suppress_add_btn)
        card.add_layout(add_row)

        self.suppressed_table = QTableWidget(0, 3, card.body)
        self.suppressed_table.setHorizontalHeaderLabels(["Email", "Reason", "Added"])
        self.suppressed_table.verticalHeader().setVisible(False)
        self.suppressed_table.verticalHeader().setDefaultSectionSize(34)
        self.suppressed_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.suppressed_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.suppressed_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.suppressed_table.setAlternatingRowColors(True)
        self.suppressed_table.setShowGrid(False)
        self.suppressed_table.setAccessibleName("Suppressed recipients")
        header = self.suppressed_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        table_page = QWidget(card.body)
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.suppressed_table)

        self.suppression_empty = EmptyState(
            "No suppressed recipients",
            "Addresses you add here are never contacted again.",
            icon="⊘",
            action_text="Add recipient",
            on_action=self._focus_suppression_email,
            parent=card.body,
            action_variant="secondary",
        )
        self.suppression_stack = QStackedWidget(card.body)
        self.suppression_stack.setMinimumHeight(150)
        self.suppression_stack.addWidget(table_page)
        self.suppression_stack.addWidget(self.suppression_empty)
        self.suppression_stack.setCurrentWidget(self.suppression_empty)
        card.add_widget(self.suppression_stack, 1)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        self.suppress_remove_btn = make_button(
            "Remove selected",
            "danger",
            tooltip="Allow sending to the selected address again",
        )
        self.suppress_refresh_btn = make_button(
            "Refresh", "ghost", tooltip="Reload the suppression list"
        )
        buttons.addWidget(self.suppress_remove_btn)
        buttons.addWidget(self.suppress_refresh_btn)
        buttons.addStretch(1)
        card.add_layout(buttons)
        return card

    def _build_appearance_card(self) -> Card:
        card = Card("Appearance", self.content)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.theme_combo = QComboBox(card.body)
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.setAccessibleName("Application theme")
        theme_block = self._field_block(card.body, "Theme", self.theme_combo)
        theme_block.setMaximumWidth(240)
        row.addWidget(theme_block)
        row.addStretch(1)
        card.add_layout(row)

        self.auto_update_check = QCheckBox(
            "Download and install updates automatically", card.body
        )
        self.auto_update_check.setToolTip(
            "When an update is found, download the verified installer and offer to restart"
        )
        card.add_widget(self.auto_update_check)
        hint = QLabel("Theme changes apply immediately.", card.body)
        hint.setProperty("role", "meta")
        card.add_widget(hint)
        return card

    def _build_data_card(self) -> Card:
        card = Card("Data & updates", self.content)

        self.data_dir_label = PathField("", card.body, read_only=True, is_folder=True)
        self.data_dir_label.setAccessibleName("Data folder")
        card.add_widget(self._field_block(card.body, "Data folder", self.data_dir_label))

        self.apps_db_label = PathField("", card.body, read_only=True)
        self.apps_db_label.setAccessibleName("Applications database")
        card.add_widget(
            self._field_block(card.body, "Applications database", self.apps_db_label)
        )

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        portable_caption = QLabel("Portable mode", card.body)
        portable_caption.setProperty("fieldLabel", True)
        self.portable_label = QLabel("No", card.body)
        self.portable_label.setAccessibleName("Portable mode")
        version_caption = QLabel("Version", card.body)
        version_caption.setProperty("fieldLabel", True)
        self.version_label = QLabel(__version__, card.body)
        self.version_label.setAccessibleName("Application version")
        grid.addWidget(portable_caption, 0, 0)
        grid.addWidget(self.portable_label, 0, 1)
        grid.addWidget(version_caption, 1, 0)
        grid.addWidget(self.version_label, 1, 1)
        grid.setColumnStretch(2, 1)
        card.add_layout(grid)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.update_check_btn = make_button(
            "Check for updates",
            "secondary",
            tooltip=f"Check whether a newer version of {APP_NAME} is available",
        )
        self.open_data_btn = make_button(
            "Open data folder",
            "ghost",
            tooltip="Open the folder that holds the databases and credentials file",
        )
        actions.addWidget(self.update_check_btn)
        actions.addWidget(self.open_data_btn)
        actions.addStretch(1)
        card.add_layout(actions)
        return card

    # -- wiring -----------------------------------------------------------
    def _connect(self) -> None:
        self.anchor_list.currentRowChanged.connect(self._on_anchor_changed)
        self.show_key_btn.toggled.connect(self._on_show_key_toggled)
        self.gmail_method_segmented.changed.connect(self._on_gmail_method_changed)
        self.client_secret_btn.clicked.connect(self._browse_client_secret)
        self.gmail_connect_btn.clicked.connect(self._connect_gmail)
        self.gmail_disconnect_btn.clicked.connect(self._disconnect_gmail)
        self.test_mail_btn.clicked.connect(self._test_gmail_login)
        self.save_credentials_btn.clicked.connect(self._save_credentials)
        self.open_env_btn.clicked.connect(self._open_env_folder)
        self.save_settings_btn.clicked.connect(self._save_settings)
        self.reset_btn.clicked.connect(self._restore_defaults)
        self.suppress_add_btn.clicked.connect(self._add_suppression)
        self.suppress_email_edit.returnPressed.connect(self._add_suppression)
        self.suppress_reason_edit.returnPressed.connect(self._add_suppression)
        self.suppress_remove_btn.clicked.connect(self._remove_suppression)
        self.suppress_refresh_btn.clicked.connect(self._refresh_suppression)
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        self.auto_update_check.toggled.connect(self._on_auto_update_toggled)
        self.update_check_btn.clicked.connect(self._check_updates)
        self.open_data_btn.clicked.connect(self._open_data_folder)
        self.state.settingChanged.connect(self._on_setting_changed)

    def _on_anchor_changed(self, row: int) -> None:
        QTimer.singleShot(0, lambda: self._scroll_to_section(row))

    def _scroll_to_section(self, row: int) -> None:
        if not (0 <= row < len(self._section_cards)):
            return
        card = self._section_cards[row]
        self.content_layout.activate()
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(max(0, min(card.y(), scrollbar.maximum())))

    # -- refresh ----------------------------------------------------------
    def refresh(self) -> None:
        """Refresh values that can change outside this page."""
        self._refresh_environment()
        self._refresh_gmail_status()
        self._refresh_suppression()

    def _refresh(self) -> None:
        settings = self.context.settings

        self.model_edit.blockSignals(True)
        self.model_edit.setCurrentText(settings.model or RECOMMENDED_MODEL)
        self.model_edit.blockSignals(False)
        self.score_spin.blockSignals(True)
        self.score_spin.setValue(int(settings.min_score))
        self.score_spin.blockSignals(False)
        tone_index = self.tone_combo.findData(settings.cover_tone)
        self.tone_combo.blockSignals(True)
        self.tone_combo.setCurrentIndex(tone_index if tone_index >= 0 else 0)
        self.tone_combo.blockSignals(False)
        length_index = self.length_combo.findData(settings.cover_length)
        self.length_combo.blockSignals(True)
        self.length_combo.setCurrentIndex(length_index if length_index >= 0 else 1)
        self.length_combo.blockSignals(False)

        theme_index = self.theme_combo.findData(settings.theme)
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentIndex(theme_index if theme_index >= 0 else 0)
        self.theme_combo.blockSignals(False)
        self.auto_update_check.blockSignals(True)
        self.auto_update_check.setChecked(bool(settings.auto_install_updates))
        self.auto_update_check.blockSignals(False)

        self.api_key_edit.setText(os.environ.get("GEMINI_API_KEY", ""))
        self.gmail_edit.setText(os.environ.get("GMAIL_ADDRESS", ""))
        self.gmail_password_edit.setText(os.environ.get("GMAIL_APP_PASSWORD", ""))
        self.client_secret_edit.setText(settings.gmail_client_secret or "")

        self._refresh_environment()
        self._on_gmail_method_changed(self.gmail_method_segmented.current_data())
        self._refresh_gmail_status()
        self._refresh_suppression()

    def _refresh_environment(self) -> None:
        env_path = paths.env_file_path()
        self.env_path_field.set_path(str(env_path))
        self.data_dir_label.set_path(str(paths.app_data_dir()))
        self.apps_db_label.set_path(self.context.settings.db_path)
        self.portable_label.setText("Yes" if paths.is_portable() else "No")
        self.version_label.setText(__version__)
        backend = credentials_store.backend_name()
        if backend:
            if os.name == "nt" or "winvault" in backend.lower():
                where = "Windows Vault (Windows Credential Manager)"
            else:
                where = f"the system keychain ({backend})"
            note = (
                f"Secrets (Gemini API key and Gmail App Password) are stored in "
                f"{where}, not in plain text. Only the Gmail address is kept in "
                f"{env_path.name}."
            )
        else:
            note = (
                "No OS credential vault is available, so secrets fall back to the "
                f"plain-text credentials file {env_path.name}."
            )
        self.credential_storage_label.setText(note)

    def _on_setting_changed(self, name: str) -> None:
        settings = self.context.settings
        if name == "model":
            self.model_edit.blockSignals(True)
            self.model_edit.setCurrentText(settings.model or RECOMMENDED_MODEL)
            self.model_edit.blockSignals(False)
        elif name == "min_score":
            self.score_spin.blockSignals(True)
            self.score_spin.setValue(int(settings.min_score))
            self.score_spin.blockSignals(False)
        elif name == "cover_tone":
            index = self.tone_combo.findData(settings.cover_tone)
            if index >= 0 and index != self.tone_combo.currentIndex():
                self.tone_combo.blockSignals(True)
                self.tone_combo.setCurrentIndex(index)
                self.tone_combo.blockSignals(False)
        elif name == "cover_length":
            index = self.length_combo.findData(settings.cover_length)
            if index >= 0 and index != self.length_combo.currentIndex():
                self.length_combo.blockSignals(True)
                self.length_combo.setCurrentIndex(index)
                self.length_combo.blockSignals(False)
        elif name == "theme":
            index = self.theme_combo.findData(settings.theme)
            if index >= 0 and index != self.theme_combo.currentIndex():
                self.theme_combo.blockSignals(True)
                self.theme_combo.setCurrentIndex(index)
                self.theme_combo.blockSignals(False)
        elif name == "auto_install_updates":
            if self.auto_update_check.isChecked() != bool(settings.auto_install_updates):
                self.auto_update_check.blockSignals(True)
                self.auto_update_check.setChecked(bool(settings.auto_install_updates))
                self.auto_update_check.blockSignals(False)
        elif name == "gmail_client_secret":
            self.client_secret_edit.setText(settings.gmail_client_secret or "")
        elif name == "db_path":
            self.apps_db_label.set_path(settings.db_path)

    # -- appearance -------------------------------------------------------
    def _theme_changed(self) -> None:
        name = self.theme_combo.currentData() or "dark"
        self.state.update_setting("theme", name)
        application = QApplication.instance()
        if isinstance(application, QApplication):
            apply_theme(application, name)
        self.status_label.setText(f"{name.capitalize()} theme applied.")

    def _on_auto_update_toggled(self, checked: bool) -> None:
        self.state.update_setting("auto_install_updates", bool(checked))

    # -- defaults ---------------------------------------------------------
    def _save_settings(self) -> None:
        model = (self.model_edit.currentText() or "").strip() or RECOMMENDED_MODEL
        self.state.update_setting("model", model)
        self.state.update_setting("min_score", int(self.score_spin.value()))
        tone = self.tone_combo.currentData() or "professional"
        self.state.update_setting("cover_tone", str(tone))
        length = self.length_combo.currentData() or "medium"
        self.state.update_setting("cover_length", str(length))
        self.status_label.setText("Defaults saved.")

    def _restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self,
            "Restore defaults",
            "Load the built-in default model, score, tone and length? "
            "Nothing is saved until you press Save defaults.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        defaults = AppSettings()
        self.model_edit.setCurrentText(defaults.model or RECOMMENDED_MODEL)
        self.score_spin.setValue(int(defaults.min_score))
        tone_index = self.tone_combo.findData(defaults.cover_tone)
        if tone_index >= 0:
            self.tone_combo.setCurrentIndex(tone_index)
        length_index = self.length_combo.findData(defaults.cover_length)
        if length_index >= 0:
            self.length_combo.setCurrentIndex(length_index)
        self.status_label.setText(
            "Defaults loaded. Press Save defaults to apply them."
        )

    # -- accounts ---------------------------------------------------------
    def _on_show_key_toggled(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_key_btn.setText("Hide" if checked else "Show")
        self.show_key_btn.setAccessibleName(
            "Hide Gemini API key" if checked else "Show Gemini API key"
        )

    def _on_gmail_method_changed(self, data: object) -> None:
        is_oauth = data != "app_password"
        self.oauth_panel.setVisible(is_oauth)
        self.app_password_panel.setVisible(not is_oauth)
        self._refresh_gmail_status()

    def _refresh_gmail_status(self) -> None:
        token = paths.gmail_token_path()
        account = database.get_setting(self.context.history, "gmail.account", "") or ""
        method = self.gmail_method_segmented.current_data()
        connected = False
        text = "Not connected."
        if method == "app_password":
            address = (
                self.gmail_edit.text().strip()
                or (os.environ.get("GMAIL_ADDRESS") or "").strip()
            )
            password = (
                self.gmail_password_edit.text().strip()
                or (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
            )
            if address and password:
                text = f"App password ready for {address}."
                connected = True
            else:
                text = "Not connected."
        elif token.exists():
            text = f"Connected as {account}." if account else "Connected."
            connected = True
        else:
            text = "Not connected."
        self.gmail_status_label.setText(text)
        self.gmail_status_label.setToolTip(
            f"OAuth token: {token}" if token.exists() else ""
        )
        self.gmail_status_label.setProperty("successText", connected)
        repolish(self.gmail_status_label)
        self.gmail_disconnect_btn.setEnabled(token.exists())

    def _save_credentials(self) -> None:
        updates = {
            "GEMINI_API_KEY": self.api_key_edit.text().strip(),
            "GMAIL_ADDRESS": self.gmail_edit.text().strip(),
            "GMAIL_APP_PASSWORD": self.gmail_password_edit.text().strip(),
        }
        env_path = paths.env_file_path()
        try:
            message = credentials_store.persist_credentials(updates, env_path)
        except OSError as exc:
            QMessageBox.critical(
                self, "Credentials", f"Could not write {env_path}:\n{exc}"
            )
            return
        self.status_label.setText(message)
        self._refresh_environment()
        self._refresh_gmail_status()
        self.state.notify_data_changed()

    def _open_data_folder(self) -> None:
        folder = paths.ensure_app_data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _open_env_folder(self) -> None:
        folder = paths.env_file_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _check_updates(self) -> None:
        checker = getattr(self.window(), "check_for_updates", None)
        if callable(checker):
            checker(manual=True)
        else:
            self.status_label.setText(f"{APP_NAME} {__version__}")

    # -- suppression list -------------------------------------------------
    def _focus_suppression_email(self) -> None:
        self.suppress_email_edit.setFocus()

    def _refresh_suppression(self) -> None:
        try:
            rows = list_suppressed(self.context.applications())
        except Exception as exc:  # noqa: BLE001
            self._suppressed_rows = []
            self.suppressed_table.setRowCount(0)
            self.suppression_stack.setCurrentWidget(self.suppression_empty)
            self.status_label.setText(f"Could not read the suppression list: {exc}")
            return
        self._suppressed_rows = rows
        self.suppressed_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            added = format_timestamp(row.get("created_at"))
            for column, value in enumerate(
                [row.get("email"), row.get("reason") or "", added]
            ):
                self.suppressed_table.setItem(
                    index, column, QTableWidgetItem(str(value or ""))
                )
        if rows:
            self.suppression_stack.setCurrentIndex(0)
        else:
            self.suppression_stack.setCurrentWidget(self.suppression_empty)

    def _add_suppression(self) -> None:
        email = self.suppress_email_edit.text().strip()
        if "@" not in email:
            QMessageBox.warning(self, "Suppression", "Enter a valid email address.")
            return
        try:
            add_suppressed(
                self.context.applications(), email, self.suppress_reason_edit.text().strip()
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Suppression", str(exc))
            return
        self.suppress_email_edit.clear()
        self.suppress_reason_edit.clear()
        self._refresh_suppression()
        self.status_label.setText(f"Suppressed {email}.")

    def _remove_suppression(self) -> None:
        rows = {index.row() for index in self.suppressed_table.selectedIndexes()}
        if len(rows) != 1:
            QMessageBox.information(self, "Suppression", "Select one row first.")
            return
        row = self._suppressed_rows[rows.pop()]
        answer = QMessageBox.question(
            self, "Suppression", f"Allow sending to {row.get('email')} again?"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        remove_suppressed(self.context.applications(), int(row["id"]))
        self._refresh_suppression()
        self.status_label.setText(f"Removed {row.get('email')} from the suppression list.")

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
                self,
                "Gmail API",
                "Choose the client_secret.json file from Google Cloud first.",
            )
            return
        self.state.update_setting("gmail_client_secret", secret)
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
        self.state.notify_data_changed()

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
        self.state.notify_data_changed()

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


__all__ = [
    "GMAIL_METHODS",
    "MODEL_CHOICES",
    "SECTION_TITLES",
    "SettingsPage",
]
