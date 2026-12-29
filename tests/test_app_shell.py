"""Tests for the desktop shell (run offscreen)."""

from __future__ import annotations

import pytest

from app import database
from app.main_window import MainWindow
from app.widgets.draft_dialog import DraftDialog


def test_main_window_builds(qapp, context):
    window = MainWindow(context)
    tabs = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    assert "Resume" in tabs
    assert "Jobs" in tabs
    assert "Run" in tabs
    assert "History" in tabs
    assert "Settings" in tabs
    assert window.windowTitle().startswith("Job Apply Bot")
    window.close()


def test_main_window_menus_and_mode(qapp, context):
    window = MainWindow(context)
    menus = [action.text() for action in window.menuBar().actions()]
    assert {"&File", "&Run", "&View", "&Help"} <= set(menus)
    assert window.mode_label.text().split(" · ")[0] in {"Development", "Installed", "Portable"}
    window.close()


def test_configuration_issues_in_status_bar(qapp, context):
    from app.validation import Issue

    window = MainWindow(context)
    window.set_configuration_issues(
        [Issue("error", "GEMINI_API_KEY", "Gemini API key is missing.")]
    )
    message = window.statusBar().currentMessage()
    assert "1 error" in message
    assert "Check configuration" in message

    window.set_configuration_issues([Issue("warning", "csv_path", "Jobs CSV not found")])
    assert "1 warning" in window.statusBar().currentMessage()
    window.close()


def test_update_banner_and_notify_once(qapp, context):
    from app.updates import UpdateInfo

    window = MainWindow(context)
    window._on_update_result(
        UpdateInfo("9.9.9", "https://example.test/download"), manual=False
    )
    assert "9.9.9" in window.update_label.text()
    assert "https://example.test/download" in window.update_label.text()
    assert database.get_setting(context.history, "updates.last_notified") == "9.9.9"
    window.close()


def test_manual_update_check_without_url(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: shown.append(args))
    window = MainWindow(context)
    window.check_for_updates(manual=True)
    assert shown
    assert "JOB_APPLY_BOT_UPDATE_URL" in shown[0][2]
    window.close()


def test_update_check_is_single_flight(qapp, context, monkeypatch):
    from PySide6.QtCore import QThreadPool

    window = MainWindow(context)
    window._update_worker = object()
    starts = []
    monkeypatch.setattr(QThreadPool, "start", lambda pool, worker: starts.append(worker))
    window.check_for_updates(manual=True)
    assert starts == []
    assert "already running" in window.statusBar().currentMessage()
    window.close()


def test_update_error_and_finish(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: shown.append(args))
    window = MainWindow(context)
    window._on_update_error("boom", manual=True)
    assert shown
    window._update_worker = object()
    window._on_update_finished()
    assert window._update_worker is None
    window.close()


def test_update_dialog_choices(qtbot):
    from PySide6.QtCore import Qt

    from app.updates import UpdateInfo
    from app.widgets.update_dialog import UpdateDialog

    dialog = UpdateDialog(UpdateInfo("9.9.9", "https://example.test", "notes"), True)
    qtbot.addWidget(dialog)
    qtbot.mouseClick(dialog.install_btn, Qt.MouseButton.LeftButton)
    assert dialog.choice == "install"

    dialog = UpdateDialog(UpdateInfo("9.9.9"), False, "not available here")
    qtbot.addWidget(dialog)
    assert not dialog.install_btn.isEnabled()
    qtbot.mouseClick(dialog.open_btn, Qt.MouseButton.LeftButton)
    assert dialog.choice == "open"


def test_update_result_auto_installs(qapp, context, monkeypatch):
    from app import auto_update
    from app.updates import ReleaseAsset, UpdateInfo

    context.settings.auto_install_updates = True
    asset = ReleaseAsset("JobApplyBot-Setup-9.9.9.exe", "https://dl/setup.exe")
    info = UpdateInfo("9.9.9", "https://example.test/release", "", (asset,))
    monkeypatch.setattr(auto_update, "can_auto_update", lambda: True)

    window = MainWindow(context)
    captured = []
    monkeypatch.setattr(window, "_install_update", captured.append)
    window._on_update_result(info, manual=False)
    assert captured == [info]
    window.close()


def test_window_geometry_persisted(qapp, context):
    window = MainWindow(context)
    window.resize(900, 640)
    window.close()
    saved = database.load_window_state(context.history, "main.geometry")
    assert saved


def test_jobs_tab_add_and_collect(qapp, context):
    window = MainWindow(context)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "hr@acme.test", "Build things"])
    jobs = tab._collect()
    assert jobs == [
        {
            "company": "Acme",
            "role": "Dev",
            "hr_email": "hr@acme.test",
            "job_description": "Build things",
        }
    ]
    window.close()


def test_jobs_tab_collect_rejects_incomplete_row(qapp, context):
    window = MainWindow(context)
    tab = window.jobs_tab
    tab._add_row(["Acme", "", "", ""])
    with pytest.raises(ValueError, match="missing"):
        tab._collect()
    tab.model.setRowCount(0)
    window.close()


def test_jobs_tab_collect_rejects_duplicate_emails(qapp, context):
    window = MainWindow(context)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "same@acme.test", "A"])
    tab._add_row(["Beta", "QA", "SAME@acme.test", "B"])
    with pytest.raises(ValueError, match="Duplicate HR email"):
        tab._collect()
    window.close()


def test_jobs_tab_filter(qapp, context):
    window = MainWindow(context)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "hr@acme.test", "Build things"])
    tab._add_row(["Beta", "QA", "qa@beta.test", "Test things"])
    tab.search_edit.setText("acme")
    assert tab.proxy.rowCount() == 1
    tab.search_edit.setText("things")
    assert tab.proxy.rowCount() == 2
    tab.search_edit.setText("nothing")
    assert tab.proxy.rowCount() == 0
    tab.search_edit.setText("")
    assert tab.proxy.rowCount() == 2
    window.close()


def test_jobs_tab_duplicate_selected(qapp, context):
    window = MainWindow(context)
    tab = window.jobs_tab
    tab._add_row(["Acme", "Dev", "hr@acme.test", "Build things"])
    tab.table.selectRow(0)
    tab._duplicate_selected()
    assert tab.model.rowCount() == 2
    assert tab.model.item(1, 0).text() == "Acme"
    window.close()


def test_jobs_tab_autoloads_configured_csv(qapp, context, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    header = "company,role,hr_email,job_description\n"
    primary = tmp_path / "jobs.csv"
    primary.write_text(
        header + "Acme,Dev,hr@acme.test,Build\nBeta,QA,qa@beta.test,Test\n",
        encoding="utf-8",
    )
    alternate = tmp_path / "alt.csv"
    alternate.write_text(header + "Gamma,SRE,sre@gamma.test,Ops\n", encoding="utf-8")

    def _no_dialog(*args, **kwargs):
        raise AssertionError("startup/autoload must not show modal dialogs")

    monkeypatch.setattr(QMessageBox, "critical", _no_dialog)
    monkeypatch.setattr(QMessageBox, "warning", _no_dialog)

    window = MainWindow(context)
    tab = window.jobs_tab
    assert tab.model.rowCount() == 2
    assert tab.model.item(0, 0).text() == "Acme"

    context.update_setting("csv_path", str(alternate))
    assert tab.model.rowCount() == 1
    assert tab.model.item(0, 0).text() == "Gamma"

    context.update_setting("csv_path", str(tmp_path / "missing.csv"))
    assert tab.model.rowCount() == 0
    assert "missing.csv" in tab.status_label.text()
    window.close()


def test_job_description_dialog(qapp):
    from app.widgets.jobs_tab import JobDescriptionDialog

    dialog = JobDescriptionDialog("old text")
    dialog.editor.setPlainText("  new text  ")
    assert dialog.text() == "new text"


def test_csv_from_mime():
    from PySide6.QtCore import QMimeData, QUrl

    from app.widgets.jobs_tab import JobsTab

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("C:/tmp/other.txt"), QUrl.fromLocalFile("C:/tmp/jobs.csv")])
    assert JobsTab._csv_from_mime(mime) == "C:/tmp/jobs.csv"

    empty = QMimeData()
    assert JobsTab._csv_from_mime(empty) is None


def test_pdf_from_mime():
    from PySide6.QtCore import QMimeData, QUrl

    from app.widgets.resume_tab import ResumeTab

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("C:/tmp/notes.txt"), QUrl.fromLocalFile("C:/tmp/cv.pdf")])
    assert ResumeTab._pdf_from_mime(mime) == "C:/tmp/cv.pdf"

    empty = QMimeData()
    assert ResumeTab._pdf_from_mime(empty) is None


def test_resume_profiles(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    window = MainWindow(context)
    tab = window.resume_tab
    tab.path_edit.setText("C:/docs/cv.pdf")
    tab._path_committed()

    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("Backend", True))
    tab._save_profile()
    assert tab.profile_combo.count() == 2
    assert tab.profile_combo.currentData() is not None

    tab.path_edit.setText("C:/other.pdf")
    tab._path_committed()
    assert tab.profile_combo.currentIndex() == 0

    tab.profile_combo.setCurrentIndex(1)
    assert context.settings.resume_path == "C:/docs/cv.pdf"

    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    tab._delete_profile()
    assert tab.profile_combo.count() == 1
    window.close()


def test_run_tab_log_is_capped(qapp, context, monkeypatch):
    from ui.pages import campaign as campaign_module

    monkeypatch.setattr(campaign_module, "MAX_LOG_BLOCKS", 5)
    window = MainWindow(context)
    tab = window.run_tab
    for index in range(20):
        tab._append_log(f"line {index}")
    assert tab.log_view.document().blockCount() <= 6
    assert "line 19" in tab.log_view.toPlainText()
    window.close()


def test_run_tab_outcome_table_and_history(qapp, context):
    from src.batch import JobOutcome

    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=70,
        model="m",
        resume_path="r",
        csv_path="c",
    )
    window = MainWindow(context)
    tab = window.run_tab
    tab._run_id = run_id
    outcome = JobOutcome(
        job={
            "company": "Acme",
            "role": "Dev",
            "hr_email": "hr@acme.test",
            "job_description": "",
        },
        status="dry_run",
        result={"fit_score": 88, "subject": "S", "body": "B"},
    )
    tab._on_outcome(outcome)
    assert tab.outcome_table.rowCount() == 1
    assert tab.dry_stat.value_label.text() == "1"
    items = database.get_run_items(context.history, run_id)
    assert items and items[0]["company"] == "Acme"
    window.close()


def test_run_tab_result_updates_summary(qapp, context):
    from src.batch import RunSummary

    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=70,
        model="m",
        resume_path="r",
        csv_path="c",
    )
    window = MainWindow(context)
    tab = window.run_tab
    tab._run_id = run_id
    tab._elapsed.start()
    tab._on_result(RunSummary(evaluated=3, sent=1, dry_run=1, skipped=1))
    assert tab.evaluated_stat.value_label.text() == "3"
    assert tab.sent_stat.value_label.text() == "1"
    run = database.get_run(context.history, run_id)
    assert run["status"] == "completed"
    assert run["evaluated"] == 3
    window.close()


def test_history_tracking_save(qapp, context):
    from PySide6.QtCore import QDate

    from src.db import list_applications, log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    window = MainWindow(context)
    history = window.history_tab
    history.apps_table.selectRow(0)
    history.stage_combo.setCurrentIndex(history.stage_combo.findData("interview"))
    history.follow_up_enabled.setChecked(True)
    history.follow_up_date.setDate(QDate(2026, 1, 1))
    history.notes_edit.setPlainText("Call back")
    history._save_tracking()

    row = list_applications(context.applications())[0]
    assert row["stage"] == "interview"
    assert row["notes"] == "Call back"
    assert row["follow_up_at"] == "2026-01-01"
    window.close()


def test_follow_up_badge(qapp, context):
    from src.db import log_application, update_application_tracking

    app_id = log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    update_application_tracking(
        context.applications(), app_id, follow_up_at="2020-01-01"
    )
    window = MainWindow(context)
    assert "1 follow-up" in window.follow_up_label.text()
    assert not window.follow_up_label.isHidden()
    window.close()


def test_history_export_csv(qapp, context, tmp_path):
    from src.db import log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=70,
        model="m",
        resume_path="r",
        csv_path="c",
    )
    database.record_run_item(
        context.history,
        run_id,
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        status="dry_run",
        subject="Subject",
        body="Body",
    )
    database.finish_run(context.history, run_id, status="completed", evaluated=1, dry_run=1)

    window = MainWindow(context)
    history = window.history_tab

    apps_csv = tmp_path / "apps.csv"
    assert history.export_applications_to_csv(apps_csv) == 1
    assert "Acme" in apps_csv.read_text(encoding="utf-8")

    history.runs_table.selectRow(0)
    items_csv = tmp_path / "items.csv"
    assert history.export_run_items_to_csv(items_csv) == 1
    assert "Acme" in items_csv.read_text(encoding="utf-8")
    window.close()


def test_run_tab_apply_options(qapp, context):
    from src.batch import RunOptions

    window = MainWindow(context)
    options = RunOptions(
        resume_path="C:/a.pdf",
        csv_path="C:/b.csv",
        db_path="x",
        min_score=42,
        send=False,
        cover_tone="friendly",
        cover_length="short",
        evaluate_workers=3,
        send_delay=7,
        max_sends_per_day=9,
    )
    window.run_tab.apply_options(options)
    tab = window.run_tab
    assert tab.resume_edit.text() == "C:/a.pdf"
    assert tab.csv_edit.text() == "C:/b.csv"
    assert tab.score_spin.value() == 42
    assert tab.tone_combo.currentData() == "friendly"
    assert tab.length_combo.currentData() == "short"
    assert tab.workers_spin.value() == 3
    assert tab.delay_spin.value() == 7
    assert tab.cap_spin.value() == 9
    window.close()


def test_history_pagination(qapp, context, monkeypatch):
    from src.db import log_application
    from ui.pages import activity as activity_module
    from ui.pages import tracker as tracker_module

    monkeypatch.setattr(tracker_module, "PAGE_SIZE", 2)
    monkeypatch.setattr(activity_module, "PAGE_SIZE", 2)
    for index in range(3):
        log_application(
            context.applications(),
            company=f"C{index}",
            role="R",
            recipient_email=f"e{index}@x.test",
            fit_score=70,
            subject="S",
            body="B",
            status="sent",
        )
    for _ in range(3):
        database.start_run(
            context.history,
            mode="dry_run",
            min_score=70,
            model="m",
            resume_path="r",
            csv_path="c",
        )

    window = MainWindow(context)
    history = window.history_tab
    assert history.apps_table.rowCount() == 2
    assert "Page 1 of 2" in history.apps_page_label.text()
    history._apps_next_page()
    assert history.apps_table.rowCount() == 1
    assert "Page 2 of 2" in history.apps_page_label.text()
    history._apps_previous_page()
    assert history.apps_table.rowCount() == 2

    assert history.runs_table.rowCount() == 2
    assert "Page 1 of 2" in history.runs_page_label.text()
    history._runs_next_page()
    assert history.runs_table.rowCount() == 1
    assert "Page 2 of 2" in history.runs_page_label.text()
    window.close()


def test_history_scheduled_page(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    database.schedule_run(
        context.history, "2099-01-01T00:00:00+00:00", '{"send": false}'
    )
    window = MainWindow(context)
    history = window.history_tab
    assert history.scheduled_table.rowCount() == 1
    history.scheduled_table.selectRow(0)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    history._cancel_schedule()
    assert database.list_scheduled_runs(context.history)[0]["status"] == "cancelled"
    window.close()


def test_history_filters(qapp, context):
    from src.db import log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=70,
        model="m",
        resume_path="r",
        csv_path="c",
    )
    database.finish_run(context.history, run_id, status="completed")

    window = MainWindow(context)
    history = window.history_tab
    history.search_edit.setText("nothing-matches")
    history._search_timer.stop()
    history._refresh_applications()
    assert history.apps_table.rowCount() == 0
    history.search_edit.setText("acme")
    history._refresh_applications()
    assert history.apps_table.rowCount() == 1

    history.run_status_filter.setCurrentIndex(1)  # completed
    history._refresh_runs()
    assert history.runs_table.rowCount() == 1
    window.close()


def test_history_mark_as_sent(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from src.db import log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="dry_run",
    )
    window = MainWindow(context)
    history = window.history_tab
    history.apps_table.selectRow(0)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    history._mark_selected_sent()
    assert history._application_rows[0]["status"] == "sent"
    window.close()


def test_history_delete_record(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from src.db import log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    window = MainWindow(context)
    history = window.history_tab
    history.apps_table.selectRow(0)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    history._delete_selected_application()
    assert history.apps_table.rowCount() == 0
    window.close()


def test_settings_has_section_tabs(qapp, context):
    window = MainWindow(context)
    tab = window.settings_tab
    titles = [
        tab.anchor_list.item(index).text()
        for index in range(tab.anchor_list.count())
    ]
    assert titles == [
        "Accounts",
        "Defaults",
        "Suppression list",
        "Appearance",
        "Data & updates",
    ]
    window.close()


def test_settings_suppression_add_remove(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    window = MainWindow(context)
    tab = window.settings_tab
    tab.suppress_email_edit.setText("hr@blocked.test")
    tab.suppress_reason_edit.setText("bounced")
    tab._add_suppression()
    assert tab.suppressed_table.rowCount() == 1
    assert tab.suppressed_table.item(0, 0).text() == "hr@blocked.test"

    tab.suppressed_table.selectRow(0)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    tab._remove_suppression()
    assert tab.suppressed_table.rowCount() == 0
    window.close()


def test_settings_theme_toggle(qapp, context, monkeypatch):
    from ui.pages import settings as module

    calls = []
    monkeypatch.setattr(module, "apply_theme", lambda app, name: calls.append(name))
    window = MainWindow(context)
    tab = window.settings_tab
    tab.theme_combo.setCurrentIndex(tab.theme_combo.findData("light"))
    assert context.settings.theme == "light"
    assert calls == ["light"]

    tab.theme_combo.setCurrentIndex(tab.theme_combo.findData("dark"))
    assert context.settings.theme == "dark"
    assert calls == ["light", "dark"]
    window.close()


def test_history_layout_has_details_group(qapp, context):
    from ui.widgets.drawer import Drawer

    window = MainWindow(context)
    history = window.history_tab
    assert isinstance(history.drawer, Drawer)
    assert history.drawer.title() == "Application details"
    assert history.app_subject is not None
    assert history.app_body is not None
    assert history.stage_combo is not None
    assert history.notes_edit is not None
    window.close()


def test_history_reuse_run_settings(qapp, context):
    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=42,
        model="gemini-test",
        resume_path="C:/docs/cv.pdf",
        csv_path="C:/docs/jobs.csv",
    )
    database.finish_run(context.history, run_id, status="completed")

    window = MainWindow(context)
    history = window.history_tab
    history.runs_table.selectRow(0)
    history._reuse_run_settings()
    assert window.run_tab.resume_edit.text() == "C:/docs/cv.pdf"
    assert window.run_tab.csv_edit.text() == "C:/docs/jobs.csv"
    assert window.run_tab.model_edit.text() == "gemini-test"
    assert window.run_tab.score_spin.value() == 42
    assert window.tabs.currentWidget() is window.run_tab
    window.close()


def test_run_tab_effective_delivery(qapp, context, tmp_path, monkeypatch):
    from app import paths

    token = tmp_path / "gmail_token.json"
    monkeypatch.setattr(paths, "gmail_token_path", lambda: token)
    window = MainWindow(context)
    tab = window.run_tab

    tab.delivery_combo.setCurrentIndex(tab.delivery_combo.findData("auto"))
    assert tab._effective_delivery() == "smtp"
    token.write_text("{}", encoding="utf-8")
    assert tab._effective_delivery() == "gmail_api"
    tab.delivery_combo.setCurrentIndex(tab.delivery_combo.findData("smtp"))
    assert tab._effective_delivery() == "smtp"
    window.close()


def test_settings_gmail_status_and_disconnect(qapp, context, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from app import paths

    token = tmp_path / "gmail_token.json"
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(paths, "gmail_token_path", lambda: token)
    database.set_setting(context.history, "gmail.account", "me@example.com")

    window = MainWindow(context)
    tab = window.settings_tab
    tab._refresh_gmail_status()
    assert "Connected as me@example.com" in tab.gmail_status_label.text()

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    tab._disconnect_gmail()
    assert not token.exists()
    assert database.get_setting(context.history, "gmail.account") is None
    assert "Not connected" in tab.gmail_status_label.text()
    window.close()


def test_history_clear_all(qapp, context, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from app import backups
    from src.db import log_application

    monkeypatch.setattr(
        backups,
        "backup_connection",
        lambda *args, **kwargs: None,
    )

    for index in range(2):
        log_application(
            context.applications(),
            company=f"Acme {index}",
            role="Dev",
            recipient_email=f"hr{index}@acme.test",
            fit_score=80,
            subject="Subject",
            body="Body",
            status="sent",
        )
    window = MainWindow(context)
    history = window.history_tab
    assert history.apps_table.rowCount() == 2
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    history._clear_all_applications()
    assert history.apps_table.rowCount() == 0
    window.close()


def test_draft_dialog_approve_uses_edits(qapp):
    job = {"company": "Acme", "role": "Dev", "hr_email": "hr@acme.test", "job_description": ""}
    result = {
        "applicant_name": "Jane",
        "fit_score": 88,
        "matched_skills": ["Python"],
        "subject": "Old subject",
        "body": "Old body",
    }
    dialog = DraftDialog(job, result, send_mode=False)
    dialog.subject_edit.setText("New subject")
    dialog.body_edit.setPlainText("New body")
    dialog._approve()
    assert dialog.decision == "send"
    assert dialog.draft["subject"] == "New subject"
    assert dialog.draft["body"] == "New body"


def test_draft_dialog_reject_skips(qapp):
    job = {"company": "Acme", "role": "Dev", "hr_email": "hr@acme.test", "job_description": ""}
    result = {
        "applicant_name": "Jane",
        "fit_score": 88,
        "matched_skills": [],
        "subject": "S",
        "body": "B",
    }
    dialog = DraftDialog(job, result, send_mode=True)
    dialog.reject()
    assert dialog.decision == "skip"


def test_history_tab_lists_applications_and_runs(qapp, context):
    from src.db import log_application

    log_application(
        context.applications(),
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="Subject",
        body="Body",
        status="sent",
    )
    run_id = database.start_run(
        context.history,
        mode="dry_run",
        min_score=70,
        model="gemini-test",
        resume_path="resume.pdf",
        csv_path="jobs.csv",
    )
    database.record_run_item(
        context.history,
        run_id,
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        status="dry_run",
        subject="Subject",
        body="Body",
    )
    database.finish_run(context.history, run_id, status="completed", evaluated=1, dry_run=1)

    window = MainWindow(context)
    history = window.history_tab
    assert history.apps_table.rowCount() == 1
    assert history.runs_table.rowCount() == 1

    history.runs_table.selectRow(0)
    assert history.run_items_table.rowCount() == 1
    history.run_items_table.selectRow(0)
    assert "Subject" in history.run_item_details.toPlainText()
    window.close()


def test_settings_tab_saves_settings(qapp, context):
    window = MainWindow(context)
    tab = window.settings_tab
    tab.model_edit.setCurrentText("gemini-test")
    tab.score_spin.setValue(55)
    tab._save_settings()
    assert context.settings.model == "gemini-test"
    assert context.settings.min_score == 55
    assert database.get_setting(context.history, "app.model") == "gemini-test"
    assert database.get_setting(context.history, "app.min_score") == "55"
    window.close()


def test_settings_tab_saves_credentials(qapp, context, tmp_path, monkeypatch):
    from app import credentials as credentials_store
    from app import paths

    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nGEMINI_API_KEY=old\nOTHER=keep\n", encoding="utf-8")
    monkeypatch.setattr(paths, "env_file_path", lambda: env_file)
    monkeypatch.setattr(credentials_store, "available", lambda: False)
    monkeypatch.setenv("GEMINI_API_KEY", "old")
    monkeypatch.setenv("GMAIL_ADDRESS", "")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "")

    window = MainWindow(context)
    tab = window.settings_tab
    tab.api_key_edit.setText("new-key")
    tab.gmail_edit.setText("me@gmail.com")
    tab.gmail_password_edit.setText("app-pass")
    tab._save_credentials()

    text = env_file.read_text(encoding="utf-8")
    assert "# comment" in text
    assert "GEMINI_API_KEY=new-key" in text
    assert "GMAIL_ADDRESS=me@gmail.com" in text
    assert "GMAIL_APP_PASSWORD=app-pass" in text
    assert "OTHER=keep" in text
    window.close()


def test_settings_tab_saves_credentials_to_keychain(qapp, context, tmp_path, monkeypatch):
    from app import credentials as credentials_store
    from app import paths

    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=old\nGMAIL_APP_PASSWORD=old-pass\n", encoding="utf-8")
    monkeypatch.setattr(paths, "env_file_path", lambda: env_file)
    stored = {}
    monkeypatch.setattr(credentials_store, "available", lambda: True)
    monkeypatch.setattr(credentials_store, "backend_name", lambda: "Fake Keychain")
    monkeypatch.setattr(
        credentials_store,
        "set_secret",
        lambda name, value: bool(stored.__setitem__(name, value)) or True,
    )
    monkeypatch.setenv("GEMINI_API_KEY", "old")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "old-pass")

    window = MainWindow(context)
    tab = window.settings_tab
    tab.api_key_edit.setText("secret-key")
    tab.gmail_edit.setText("me@gmail.com")
    tab.gmail_password_edit.setText("secret-pass")
    tab._save_credentials()

    assert stored == {"GEMINI_API_KEY": "secret-key", "GMAIL_APP_PASSWORD": "secret-pass"}
    text = env_file.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=" not in text
    assert "GMAIL_APP_PASSWORD=" not in text
    assert "GMAIL_ADDRESS=me@gmail.com" in text
    assert "Fake Keychain" in tab.status_label.text()
    window.close()
