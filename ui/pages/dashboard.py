"""Dashboard page: setup checklist, all-time stats, next run and quick start."""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from app import paths
from src.batch import load_jobs
from src.db import application_status_counts, count_follow_ups_due
from ui.app_state import AppState
from ui.utils import format_timestamp
from ui.widgets import make_button
from ui.widgets.card import Card
from ui.widgets.stat_tile import StatTile

CHECKLIST_ITEMS = [
    ("resume", "Resume", "Choose your resume PDF on the Profile page.", "profile", "Fix"),
    ("jobs", "Jobs", "Import or add the jobs you want to apply to.", "jobs", "Fix"),
    ("gemini", "Gemini API key", "Add your Gemini API key in Settings → Accounts.", "settings", "Fix"),
    ("gmail", "Gmail connection", "Connect Gmail (OAuth) or add an App Password in Settings → Accounts.", "settings", "Fix"),
]


class _ChecklistRow(QFrame):
    def __init__(
        self,
        key: str,
        title: str,
        description: str,
        action_text: str,
        on_action,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.setProperty("checklistRow", True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(10)

        self.status_icon = QLabel("○", self)
        self.status_icon.setFixedWidth(20)
        self.status_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_icon, 0, Qt.AlignmentFlag.AlignTop)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(1)
        self.title_label = QLabel(title, self)
        self.title_label.setStyleSheet("font-weight: 600;")
        self.description_label = QLabel(description, self)
        self.description_label.setProperty("role", "meta")
        self.description_label.setWordWrap(True)
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.description_label)
        layout.addLayout(text_layout, 1)

        self.action_btn = make_button(action_text, "link")
        self.action_btn.setAccessibleName(f"Fix {title}")
        self.action_btn.clicked.connect(on_action)
        layout.addWidget(self.action_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_done(self, done: bool) -> None:
        from ui import theme

        t = theme.tokens()
        if done:
            self.status_icon.setText("✓")
            self.status_icon.setStyleSheet(
                f"color: {t['success']}; font-size: 14px; font-weight: 700;"
            )
            self.status_icon.setToolTip("Done")
            self.action_btn.setVisible(False)
        else:
            self.status_icon.setText("○")
            self.status_icon.setStyleSheet(f"color: {t['muted']}; font-size: 14px;")
            self.status_icon.setToolTip("Not set up yet")
            self.action_btn.setVisible(True)


class DashboardPage(QWidget):
    """Landing page with setup checklist, all-time stats and next scheduled run."""

    navigateRequested = Signal(str)
    startRequested = Signal()

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.context = state.context
        self._checklist_rows: dict[str, _ChecklistRow] = {}
        self._build_ui()
        self._connect()
        self.refresh()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)
        title_layout = QVBoxLayout()
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(2)
        title = QLabel("Dashboard", self)
        title.setProperty("role", "title")
        title_layout.addWidget(title)
        subtitle = QLabel("Overview of your setup and job search at a glance.", self)
        subtitle.setProperty("role", "meta")
        title_layout.addWidget(subtitle)
        header.addLayout(title_layout, 1)
        self.start_campaign_btn = make_button(
            "Start campaign",
            "primary",
            tooltip="Go to Campaign and start the batch (Ctrl+Enter)",
            accessible_name="Start campaign",
        )
        header.addWidget(self.start_campaign_btn)
        layout.addLayout(header)

        # Checklist ---------------------------------------------------------
        self.checklist_card = Card("Setup checklist", self)
        self.checklist_hint = QLabel(
            "Complete these four steps before sending applications.", self.checklist_card.body
        )
        self.checklist_hint.setProperty("role", "meta")
        self.checklist_hint.setWordWrap(True)
        self.checklist_card.add_widget(self.checklist_hint)
        for key, item_title, description, target, action_text in CHECKLIST_ITEMS:
            row = _ChecklistRow(
                key,
                item_title,
                description,
                action_text,
                lambda _=False, page=target: self.navigateRequested.emit(page),
                self.checklist_card.body,
            )
            self._checklist_rows[key] = row
            self.checklist_card.add_widget(row)
        layout.addWidget(self.checklist_card)

        # Stats -------------------------------------------------------------
        stats_header = QLabel("All time", self)
        stats_header.setProperty("role", "section")
        layout.addWidget(stats_header)

        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(0, 0, 0, 0)
        stats_row.setSpacing(12)
        self.sent_stat = StatTile("Sent", 0, self)
        self.dry_run_stat = StatTile("Dry-run", 0, self)
        self.skipped_stat = StatTile("Skipped", 0, self)
        self.follow_ups_stat = StatTile("Follow-ups due", 0, self)
        for tile in (
            self.sent_stat,
            self.dry_run_stat,
            self.skipped_stat,
            self.follow_ups_stat,
        ):
            stats_row.addWidget(tile, 1)
        layout.addLayout(stats_row)

        # Next scheduled run -----------------------------------------------
        self.schedule_card = Card("Next scheduled run", self)
        self.next_run_label = QLabel("No scheduled runs.", self.schedule_card.body)
        self.next_run_label.setWordWrap(True)
        self.next_run_label.setProperty("muted", True)
        self.schedule_card.add_widget(self.next_run_label)
        self.schedule_btn = make_button(
            "Schedule a run…",
            "ghost",
            tooltip="Open Campaign to schedule a run",
            accessible_name="Schedule a run from Campaign",
        )
        self.schedule_card.add_action(self.schedule_btn)
        layout.addWidget(self.schedule_card)
        layout.addStretch(1)

    def _connect(self) -> None:
        self.start_campaign_btn.clicked.connect(self.startRequested.emit)
        self.schedule_btn.clicked.connect(lambda: self.navigateRequested.emit("campaign"))
        self.state.settingChanged.connect(self._on_setting_changed)
        self.state.dataChanged.connect(self.refresh)

    def _on_setting_changed(self, name: str) -> None:
        if name in {
            "resume_path",
            "csv_path",
            "db_path",
            "theme",
        }:
            self.refresh()

    # -- data -------------------------------------------------------------
    def refresh(self) -> None:
        self._refresh_checklist()
        self._refresh_stats()
        self._refresh_next_run()

    def _refresh_checklist(self) -> None:
        settings = self.context.settings
        resume = settings.resume_path.strip()
        resume_done = bool(resume) and Path(resume).exists()

        csv_path = settings.csv_path.strip()
        jobs_done = False
        if csv_path and Path(csv_path).exists():
            try:
                jobs_done = len(load_jobs(csv_path)) > 0
            except Exception:
                jobs_done = False

        gemini_done = bool((os.environ.get("GEMINI_API_KEY") or "").strip())

        gmail_done = paths.gmail_token_path().exists() or bool(
            (os.environ.get("GMAIL_ADDRESS") or "").strip()
            and (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
        )

        states = {
            "resume": resume_done,
            "jobs": jobs_done,
            "gemini": gemini_done,
            "gmail": gmail_done,
        }
        for key, row in self._checklist_rows.items():
            row.set_done(bool(states.get(key)))
        remaining = sum(1 for done in states.values() if not done)
        if remaining:
            self.checklist_hint.setText(
                f"{remaining} of {len(states)} steps left before you can send applications."
            )
        else:
            self.checklist_hint.setText("Everything is set up — you're ready to start a campaign.")

    def _refresh_stats(self) -> None:
        try:
            conn = self.context.applications()
            counts = application_status_counts(conn)
            due = count_follow_ups_due(conn)
        except Exception:
            counts = {}
            due = 0
        self.sent_stat.set_value(int(counts.get("sent", 0)))
        self.dry_run_stat.set_value(int(counts.get("dry_run", 0)))
        self.skipped_stat.set_value(int(counts.get("skipped", 0)))
        self.follow_ups_stat.set_value(int(due))

    def _refresh_next_run(self) -> None:
        from app import database

        try:
            rows = database.list_scheduled_runs(self.context.history, status="pending")
        except Exception:
            rows = []
        if not rows:
            self.next_run_label.setText("No scheduled runs. Schedule one from the Campaign page.")
            self.next_run_label.setProperty("muted", True)
            self._repolish_label()
            return
        next_row = min(rows, key=lambda row: str(row.get("run_at") or ""))
        when = format_timestamp(str(next_row.get("run_at") or ""))
        try:
            options = json.loads(next_row.get("options_json") or "{}")
        except (TypeError, ValueError):
            options = {}
        mode = "Send" if isinstance(options, dict) and options.get("send") else "Dry-run"
        self.next_run_label.setText(f"{when} · {mode}")
        self.next_run_label.setProperty("muted", False)
        self._repolish_label()

    def _repolish_label(self) -> None:
        style = self.next_run_label.style()
        if style is not None:
            style.unpolish(self.next_run_label)
            style.polish(self.next_run_label)
        self.next_run_label.update()


__all__ = ["CHECKLIST_ITEMS", "DashboardPage"]
