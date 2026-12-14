"""Tests for filtered application listing."""

from __future__ import annotations

import pytest

from src.db import (
    add_suppressed,
    application_status_counts,
    count_applications,
    count_follow_ups_due,
    count_sent_since,
    get_llm_cache,
    init_db,
    is_suppressed,
    list_applications,
    list_suppressed,
    local_day_start_iso,
    log_application,
    prune_llm_cache,
    put_llm_cache,
    remove_suppressed,
    update_application_tracking,
)


def seed(conn) -> None:
    log_application(
        conn,
        company="Acme",
        role="Backend Dev",
        recipient_email="sent@acme.test",
        fit_score=90,
        subject="Python role",
        body="Body 1",
        status="sent",
    )
    log_application(
        conn,
        company="Beta",
        role="Data Engineer",
        recipient_email="dry@beta.test",
        fit_score=75,
        subject="Data role",
        body="Body 2",
        status="dry_run",
    )
    log_application(
        conn,
        company="Gamma",
        role="QA",
        recipient_email="skip@gamma.test",
        fit_score=40,
        subject="QA role",
        body="Body 3",
        status="skipped",
    )


def test_list_applications_all_and_order(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    rows = list_applications(conn)
    assert len(rows) == 3
    assert rows[0]["company"] == "Gamma"  # newest first
    conn.close()


def test_list_applications_status_filter(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    rows = list_applications(conn, status="sent")
    assert [row["recipient_email"] for row in rows] == ["sent@acme.test"]
    conn.close()


def test_list_applications_search(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    assert len(list_applications(conn, search="acme")) == 1
    assert len(list_applications(conn, search="role")) == 3
    assert list_applications(conn, search="nothing-here") == []
    conn.close()


def test_list_applications_limit(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    assert len(list_applications(conn, limit=2)) == 2
    conn.close()


def test_count_and_offset(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    assert count_applications(conn) == 3
    assert count_applications(conn, status="sent") == 1
    first = list_applications(conn, limit=2)
    second = list_applications(conn, limit=2, offset=2)
    assert len(first) == 2
    assert len(second) == 1
    assert {row["id"] for row in first}.isdisjoint({row["id"] for row in second})
    assert count_applications(conn, search="acme") == 1
    conn.close()


def test_application_status_counts(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    seed(conn)
    assert application_status_counts(conn) == {"sent": 1, "dry_run": 1, "skipped": 1}
    conn.close()


def test_tracking_and_follow_ups(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    app_id = log_application(
        conn,
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="S",
        body="B",
        status="sent",
    )
    update_application_tracking(
        conn, app_id, stage="interview", notes="Round 2", follow_up_at="2020-01-01"
    )
    row = list_applications(conn)[0]
    assert row["stage"] == "interview"
    assert row["notes"] == "Round 2"
    assert count_follow_ups_due(conn) == 1
    assert len(list_applications(conn, stage="interview")) == 1
    assert len(list_applications(conn, follow_up_due=True)) == 1

    # Closed stages are no longer due.
    update_application_tracking(conn, app_id, stage="offer")
    assert count_follow_ups_due(conn) == 0
    assert list_applications(conn, follow_up_due=True) == []

    # Re-logging delivery status keeps tracking data.
    log_application(
        conn,
        company="Acme",
        role="Dev",
        recipient_email="hr@acme.test",
        fit_score=80,
        subject="S",
        body="B",
        status="sent",
    )
    assert list_applications(conn)[0]["stage"] == "offer"
    with pytest.raises(ValueError):
        update_application_tracking(conn, app_id, stage="bogus")
    conn.close()


def test_count_sent_since(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    log_application(
        conn,
        company="Old",
        role="Dev",
        recipient_email="old@example.com",
        fit_score=70,
        subject="S",
        body="B",
        status="sent",
        applied_at="2026-01-01T00:00:00+00:00",
    )
    log_application(
        conn,
        company="New",
        role="Dev",
        recipient_email="new@example.com",
        fit_score=70,
        subject="S",
        body="B",
        status="sent",
        applied_at="2026-06-01T00:00:00+00:00",
    )
    log_application(
        conn,
        company="Draft",
        role="Dev",
        recipient_email="draft@example.com",
        fit_score=70,
        subject="S",
        body="B",
        status="dry_run",
        applied_at="2026-06-01T00:00:00+00:00",
    )
    assert count_sent_since(conn, "2026-05-01T00:00:00+00:00") == 1
    assert count_sent_since(conn, "2025-01-01T00:00:00+00:00") == 2
    conn.close()


def test_local_day_start_is_timezone_aware():
    from datetime import datetime

    parsed = datetime.fromisoformat(local_day_start_iso())
    assert parsed.utcoffset() is not None


def test_llm_cache_roundtrip_and_prune(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    assert get_llm_cache(conn, "key") is None
    put_llm_cache(conn, "key", '{"fit_score": 80}')
    assert get_llm_cache(conn, "key") == '{"fit_score": 80}'
    put_llm_cache(conn, "key", '{"fit_score": 90}')
    assert get_llm_cache(conn, "key") == '{"fit_score": 90}'

    for index in range(5):
        put_llm_cache(conn, f"k{index}", "{}")
    removed = prune_llm_cache(conn, keep=2)
    assert removed == 4
    assert conn.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0] == 2
    conn.close()


def test_suppression_list(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    assert not is_suppressed(conn, "HR@X.test")
    contact_id = add_suppressed(conn, "HR@X.test", "bounced")
    assert is_suppressed(conn, "hr@x.test")
    assert list_suppressed(conn)[0]["reason"] == "bounced"

    add_suppressed(conn, "hr@x.test", "updated reason")
    rows = list_suppressed(conn)
    assert len(rows) == 1
    assert rows[0]["reason"] == "updated reason"

    remove_suppressed(conn, contact_id)
    assert not is_suppressed(conn, "hr@x.test")
    with pytest.raises(ValueError):
        add_suppressed(conn, "not-an-email")
    conn.close()
