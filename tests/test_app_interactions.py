"""Interaction tests driven by pytest-qt."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from app.main_window import MainWindow
from app.widgets.draft_dialog import DraftDialog

JOB = {"company": "Acme", "role": "Dev", "hr_email": "hr@acme.test", "job_description": ""}


def test_add_job_button(qtbot, context):
    window = MainWindow(context)
    qtbot.addWidget(window)
    tab = window.jobs_tab
    qtbot.mouseClick(tab.add_btn, Qt.MouseButton.LeftButton)
    assert tab.model.rowCount() == 1
    assert tab.table.model().rowCount() == 1


def test_search_filters_rows(qtbot, context):
    window = MainWindow(context)
    qtbot.addWidget(window)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "hr@acme.test", "Build things"])
    tab._add_row(["Beta", "QA", "qa@beta.test", "Test things"])
    qtbot.keyClicks(tab.search_edit, "acme")
    assert tab.proxy.rowCount() == 1
    tab.search_edit.clear()
    assert tab.proxy.rowCount() == 2


def test_remove_selected_button(qtbot, context):
    window = MainWindow(context)
    qtbot.addWidget(window)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "hr@acme.test", "Build things"])
    tab.table.selectRow(0)
    qtbot.mouseClick(tab.remove_btn, Qt.MouseButton.LeftButton)
    assert tab.model.rowCount() == 0


def test_start_run_warns_without_resume(qtbot, context, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args)
    )
    window = MainWindow(context)
    qtbot.addWidget(window)
    qtbot.mouseClick(window.run_tab.start_btn, Qt.MouseButton.LeftButton)
    assert warnings
    assert "Resume" in warnings[0][2]


def test_draft_dialog_approve_button(qtbot):
    result = {
        "applicant_name": "Jane",
        "fit_score": 88,
        "matched_skills": ["Python"],
        "subject": "Old",
        "body": "Old body",
    }
    dialog = DraftDialog(JOB, result, send_mode=False)
    qtbot.addWidget(dialog)
    dialog.subject_edit.setText("New subject")
    dialog.body_edit.setPlainText("New body")
    approve = next(
        button
        for button in dialog.findChildren(QPushButton)
        if button.text().startswith("Approve")
    )
    qtbot.mouseClick(approve, Qt.MouseButton.LeftButton)
    assert dialog.decision == "send"
    assert dialog.draft["subject"] == "New subject"
    assert dialog.draft["body"] == "New body"
