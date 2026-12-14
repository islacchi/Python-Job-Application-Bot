"""Tests for app.database and app.settings."""

from __future__ import annotations

import pytest

from app import database
from app.settings import AppSettings


@pytest.fixture()
def conn(tmp_path):
    connection = database.init_history_db(tmp_path / "history.db")
    yield connection
    connection.close()


def test_schema_tables_created(conn):
    names = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"runs", "run_items", "settings", "window_state"} <= names


def test_connection_tuning(conn):
    assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    from app.database import HISTORY_SCHEMA_VERSION
    from src.migrations import schema_version

    assert schema_version(conn) == HISTORY_SCHEMA_VERSION
    indexes = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")
    }
    assert {"idx_run_items_run_id", "idx_runs_started_at"} <= indexes


def test_settings_roundtrip(conn):
    assert database.get_setting(conn, "missing") is None
    database.set_setting(conn, "app.model", "gemini-test")
    assert database.get_setting(conn, "app.model") == "gemini-test"
    database.set_setting(conn, "app.model", "gemini-other")
    assert database.get_setting(conn, "app.model") == "gemini-other"
    assert database.get_all_settings(conn) == {"app.model": "gemini-other"}
    database.delete_setting(conn, "app.model")
    assert database.get_setting(conn, "app.model") is None


def test_window_state_roundtrip(conn):
    assert database.load_window_state(conn, "main") is None
    database.save_window_state(conn, "main", b"\x01\x02geometry")
    assert database.load_window_state(conn, "main") == b"\x01\x02geometry"
    database.save_window_state(conn, "main", b"updated")
    assert database.load_window_state(conn, "main") == b"updated"


def test_run_lifecycle(conn):
    run_id = database.start_run(
        conn,
        mode="dry_run",
        min_score=70,
        model="gemini-test",
        resume_path="resume.pdf",
        csv_path="jobs.csv",
    )
    run = database.get_run(conn, run_id)
    assert run["status"] == "running"
    assert run["started_at"]

    database.record_run_item(
        conn,
        run_id,
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=88,
        status="dry_run",
        subject="Hello",
        body="Body",
    )
    items = database.get_run_items(conn, run_id)
    assert len(items) == 1
    assert items[0]["company"] == "Acme"
    assert items[0]["fit_score"] == 88

    database.finish_run(conn, run_id, status="completed", evaluated=1, dry_run=1)
    run = database.get_run(conn, run_id)
    assert run["status"] == "completed"
    assert run["finished_at"]
    assert run["dry_run"] == 1
    assert database.list_runs(conn)[0]["id"] == run_id
    assert database.run_counts(conn) == {"runs": 1, "items": 1}


def test_finish_run_rejects_unknown_status(conn):
    run_id = database.start_run(
        conn, mode="dry_run", min_score=70, model="m", resume_path="r", csv_path="c"
    )
    with pytest.raises(ValueError):
        database.finish_run(conn, run_id, status="bogus")


def test_list_runs_status_filter(conn):
    completed = database.start_run(
        conn, mode="dry_run", min_score=70, model="m", resume_path="r", csv_path="c"
    )
    database.finish_run(conn, completed, status="completed")
    failed = database.start_run(
        conn, mode="send", min_score=60, model="m", resume_path="r", csv_path="c"
    )
    database.finish_run(conn, failed, status="failed", error="boom")

    assert [run["id"] for run in database.list_runs(conn, status="completed")] == [completed]
    assert [run["id"] for run in database.list_runs(conn, status="failed")] == [failed]
    assert len(database.list_runs(conn)) == 2
    assert database.count_runs(conn) == 2
    assert database.count_runs(conn, status="failed") == 1


def test_list_runs_offset(conn):
    ids = [
        database.start_run(
            conn, mode="dry_run", min_score=70, model="m", resume_path="r", csv_path="c"
        )
        for _ in range(3)
    ]
    first_page = database.list_runs(conn, limit=2)
    second_page = database.list_runs(conn, limit=2, offset=2)
    assert [run["id"] for run in first_page] == [ids[2], ids[1]]
    assert [run["id"] for run in second_page] == [ids[0]]


def test_recover_orphaned_runs(conn):
    running = database.start_run(
        conn, mode="dry_run", min_score=70, model="m", resume_path="r", csv_path="c"
    )
    done = database.start_run(
        conn, mode="send", min_score=50, model="m", resume_path="r2", csv_path="c2"
    )
    database.finish_run(conn, done, status="completed")

    assert database.recover_orphaned_runs(conn) == 1
    recovered = database.get_run(conn, running)
    assert recovered["status"] == "failed"
    assert recovered["finished_at"]
    assert "Interrupted" in recovered["error"]
    assert database.get_run(conn, done)["status"] == "completed"
    # Idempotent once nothing is running.
    assert database.recover_orphaned_runs(conn) == 0


def test_resume_profiles_crud(conn):
    first = database.save_resume_profile(conn, "Backend", "C:/cv-backend.pdf")
    second = database.save_resume_profile(conn, "Data", "C:/cv-data.pdf")
    names = {profile["name"] for profile in database.list_resume_profiles(conn)}
    assert names == {"Backend", "Data"}

    # Saving the same name updates the path instead of duplicating.
    assert database.save_resume_profile(conn, "Backend", "C:/cv-new.pdf") == first
    profiles = {profile["id"]: profile for profile in database.list_resume_profiles(conn)}
    assert profiles[first]["path"] == "C:/cv-new.pdf"
    assert len(profiles) == 2

    database.delete_resume_profile(conn, second)
    assert [profile["name"] for profile in database.list_resume_profiles(conn)] == ["Backend"]


def test_app_settings_defaults_and_roundtrip(conn, monkeypatch, tmp_path):
    monkeypatch.setenv("JOB_APPLY_BOT_PORTABLE", "0")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    settings = AppSettings.load(conn)
    assert settings.min_score == 70
    assert settings.resume_path.endswith("resume.pdf")

    settings.resume_path = "C:/docs/cv.pdf"
    settings.min_score = 55
    settings.save(conn)

    loaded = AppSettings.load(conn)
    assert loaded.resume_path == "C:/docs/cv.pdf"
    assert loaded.min_score == 55


def test_app_settings_ignores_invalid_min_score(conn):
    database.set_setting(conn, "app.min_score", "not-a-number")
    assert AppSettings.load(conn).min_score == 70
    database.set_setting(conn, "app.min_score", "500")
    assert AppSettings.load(conn).min_score == 100


def test_app_settings_migrates_retired_model(conn, monkeypatch):
    from src.llm_matcher import RECOMMENDED_MODEL

    monkeypatch.setenv("GEMINI_MODEL", "")
    database.set_setting(conn, "app.model", "gemini-2.5-flash")
    assert AppSettings.load(conn).model == RECOMMENDED_MODEL
    assert database.get_setting(conn, "app.model") == RECOMMENDED_MODEL


def test_app_settings_keeps_custom_model(conn, monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "")
    database.set_setting(conn, "app.model", "gemini-custom")
    assert AppSettings.load(conn).model == "gemini-custom"


def test_app_settings_theme_roundtrip(conn):
    settings = AppSettings.load(conn)
    assert settings.theme == "dark"
    settings.theme = "light"
    settings.save(conn)
    assert AppSettings.load(conn).theme == "light"


def test_app_settings_rejects_invalid_theme(conn):
    database.set_setting(conn, "app.theme", "neon")
    assert AppSettings.load(conn).theme == "dark"


def test_app_settings_throttle_roundtrip(conn):
    settings = AppSettings.load(conn)
    assert settings.send_delay == 5
    assert settings.daily_send_cap == 0
    settings.send_delay = 12
    settings.daily_send_cap = 30
    settings.save(conn)
    loaded = AppSettings.load(conn)
    assert loaded.send_delay == 12
    assert loaded.daily_send_cap == 30


def test_app_settings_clamps_throttle(conn):
    database.set_setting(conn, "app.send_delay", "9999")
    database.set_setting(conn, "app.daily_send_cap", "-5")
    settings = AppSettings.load(conn)
    assert settings.send_delay == 600
    assert settings.daily_send_cap == 0


def test_app_settings_worker_roundtrip(conn):
    settings = AppSettings.load(conn)
    assert settings.evaluate_workers == 1
    settings.evaluate_workers = 4
    settings.save(conn)
    assert AppSettings.load(conn).evaluate_workers == 4
    database.set_setting(conn, "app.evaluate_workers", "99")
    assert AppSettings.load(conn).evaluate_workers == 5


def test_app_settings_cover_style_roundtrip(conn):
    settings = AppSettings.load(conn)
    assert settings.cover_tone == "professional"
    assert settings.cover_length == "medium"
    settings.cover_tone = "friendly"
    settings.cover_length = "short"
    settings.save(conn)
    loaded = AppSettings.load(conn)
    assert loaded.cover_tone == "friendly"
    assert loaded.cover_length == "short"

    database.set_setting(conn, "app.cover_tone", "bogus")
    database.set_setting(conn, "app.cover_length", "bogus")
    fallback = AppSettings.load(conn)
    assert fallback.cover_tone == "professional"
    assert fallback.cover_length == "medium"


def test_app_settings_bool_roundtrip(conn):
    settings = AppSettings.load(conn)
    assert settings.auto_install_updates is False
    settings.auto_install_updates = True
    settings.save(conn)
    assert AppSettings.load(conn).auto_install_updates is True
    database.set_setting(conn, "app.auto_install_updates", "0")
    assert AppSettings.load(conn).auto_install_updates is False
