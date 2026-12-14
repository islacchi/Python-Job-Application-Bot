"""Tests for IMAP reply detection."""

from __future__ import annotations

from app import replies
from src.db import init_db, list_applications, log_application, update_application_tracking


def add_application(conn, email: str, stage: str | None = None) -> int:
    app_id = log_application(
        conn,
        company="Acme",
        role="Dev",
        recipient_email=email,
        fit_score=80,
        subject="S",
        body="B",
        status="sent",
    )
    if stage:
        update_application_tracking(conn, app_id, stage=stage)
    return app_id


def test_extract_senders():
    headers = [
        b"From: Recruiter <HR@Acme.test>\r\n",
        b"From: other@x.test, second@y.test\r\n",
        b"not a header",
    ]
    assert replies.extract_senders(headers) == {
        "hr@acme.test",
        "other@x.test",
        "second@y.test",
    }


def test_mark_replied_only_open_applications(tmp_path):
    conn = init_db(tmp_path / "applications.db")
    add_application(conn, "hr@acme.test")
    add_application(conn, "closed@x.test", stage="offer")
    updated = replies.mark_replied(
        conn, ["HR@acme.test", "closed@x.test", "unknown@x.test"]
    )
    assert updated == ["hr@acme.test"]
    stages = {row["recipient_email"]: row["stage"] for row in list_applications(conn)}
    assert stages["hr@acme.test"] == "replied"
    assert stages["closed@x.test"] == "offer"
    conn.close()


def test_mark_replied_empty():
    assert replies.mark_replied(None, []) == []


def test_scan_replies(tmp_path, monkeypatch):
    db_path = tmp_path / "applications.db"
    conn = init_db(db_path)
    add_application(conn, "hr@acme.test")
    conn.close()

    monkeypatch.setattr(
        replies, "fetch_senders", lambda *args, **kwargs: {"hr@acme.test"}
    )
    result = replies.scan_replies(str(db_path), "me@gmail.com", "pw")
    assert result["matched"] == 1
    assert result["recipients"] == ["hr@acme.test"]

    conn = init_db(db_path)
    assert list_applications(conn)[0]["stage"] == "replied"
    conn.close()


def test_fetch_senders_uses_imap(monkeypatch):
    class FakeIMAP:
        def __init__(self, host, timeout=None):
            self.host = host
            self.logged_out = False

        def login(self, address, password):
            self.credentials = (address, password)

        def select(self, folder, readonly=False):
            assert folder == "INBOX"
            assert readonly
            return "OK", [b"selected"]

        def search(self, charset, criteria):
            assert "SINCE" in criteria
            return "OK", [b"1 2"]

        def fetch(self, message_id, spec):
            return "OK", [
                (b"meta", b"From: person@example.test\r\n"),
                b")",
            ]

        def logout(self):
            self.logged_out = True

    fake = FakeIMAP("imap.gmail.com")
    monkeypatch.setattr(replies.imaplib, "IMAP4_SSL", lambda host, timeout=None: fake)
    senders = replies.fetch_senders("me@gmail.com", "pw")
    assert senders == {"person@example.test"}
    assert fake.credentials == ("me@gmail.com", "pw")
    assert fake.logged_out


def test_fetch_senders_login_failure(monkeypatch):
    import imaplib

    class FakeIMAP:
        def __init__(self, host, timeout=None):
            pass

        def login(self, address, password):
            raise imaplib.IMAP4.error("bad login")

        def logout(self):
            pass

    monkeypatch.setattr(
        replies.imaplib, "IMAP4_SSL", lambda host, timeout=None: FakeIMAP(host)
    )
    try:
        replies.fetch_senders("me@gmail.com", "bad")
    except RuntimeError as exc:
        assert "App Password" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
