"""Tests for Gmail API sending helpers (no network)."""

from __future__ import annotations

import base64
from email import message_from_bytes
from email.message import EmailMessage

import pytest

from src import gmail_api


class FakeResponse:
    def __init__(self, payload=None, status_code=200, ok=True, reason=""):
        self._payload = payload if payload is not None else {}
        self.status_code = status_code
        self.ok = ok
        self.reason = reason

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, get_response=None, post_response=None):
        self.get_response = get_response or FakeResponse({"emailAddress": "me@example.com"})
        self.post_response = post_response or FakeResponse({"id": "abc123"})
        self.get_calls = []
        self.post_calls = []

    def get(self, url, timeout=None):
        self.get_calls.append((url, timeout))
        return self.get_response

    def post(self, url, json=None, timeout=None):
        self.post_calls.append((url, json, timeout))
        return self.post_response


def test_get_account_email():
    session = FakeSession()
    assert gmail_api.get_account_email(object(), session=session) == "me@example.com"
    assert session.get_calls[0][0] == gmail_api.PROFILE_URL


def test_get_account_email_error():
    session = FakeSession(
        get_response=FakeResponse({"error": {"code": 401, "message": "bad token"}}, status_code=401, ok=False)
    )
    with pytest.raises(gmail_api.GmailAPIError, match="bad token"):
        gmail_api.get_account_email(object(), session=session)


def test_send_message_encodes_raw_message():
    message = EmailMessage()
    message["From"] = "me@example.com"
    message["To"] = "hr@example.com"
    message["Subject"] = "Hi"
    message.set_content("Hello")

    session = FakeSession()
    assert gmail_api.send_message(object(), message, session=session) == "abc123"
    url, payload, _ = session.post_calls[0]
    assert url == gmail_api.SEND_URL
    parsed = message_from_bytes(base64.urlsafe_b64decode(payload["raw"]))
    assert parsed["To"] == "hr@example.com"
    assert parsed["Subject"] == "Hi"


def test_send_message_reports_api_error():
    session = FakeSession(
        post_response=FakeResponse(
            {"error": {"code": 403, "message": "denied"}}, status_code=403, ok=False
        )
    )
    with pytest.raises(gmail_api.GmailAPIError, match="denied"):
        gmail_api.send_message(object(), EmailMessage(), session=session)


def test_load_credentials_missing_and_invalid(tmp_path):
    assert gmail_api.load_credentials(tmp_path / "missing.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    assert gmail_api.load_credentials(bad) is None


def test_disconnect_removes_token(tmp_path):
    token = tmp_path / "token.json"
    token.write_text("{}", encoding="utf-8")
    gmail_api.disconnect(token)
    assert not token.exists()
    gmail_api.disconnect(token)  # idempotent


def test_connect_saves_credentials_and_returns_account(tmp_path, monkeypatch):
    class FakeCredentials:
        def to_json(self):
            return '{"token": "x"}'

    class FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            return cls()

        def run_local_server(self, port=0, open_browser=True, timeout_seconds=None):
            return FakeCredentials()

    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", FakeFlow)
    monkeypatch.setattr(gmail_api, "get_account_email", lambda credentials: "me@example.com")

    secret = tmp_path / "client_secret.json"
    secret.write_text("{}", encoding="utf-8")
    token = tmp_path / "token.json"

    assert gmail_api.connect(secret, token) == "me@example.com"
    assert token.read_text(encoding="utf-8") == '{"token": "x"}'


def test_connect_tolerates_unreadable_profile(tmp_path, monkeypatch):
    class FakeCredentials:
        def to_json(self):
            return '{"token": "x"}'

    class FakeFlow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            return cls()

        def run_local_server(self, port=0, open_browser=True, timeout_seconds=None):
            return FakeCredentials()

    def fail_profile(credentials):
        raise gmail_api.GmailAPIError("insufficient scopes")

    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", FakeFlow)
    monkeypatch.setattr(gmail_api, "get_account_email", fail_profile)

    secret = tmp_path / "client_secret.json"
    secret.write_text("{}", encoding="utf-8")
    token = tmp_path / "token.json"

    assert gmail_api.connect(secret, token) == ""
    assert token.exists()


def test_connect_requires_client_secret(tmp_path):
    with pytest.raises(FileNotFoundError):
        gmail_api.connect(tmp_path / "missing.json", tmp_path / "token.json")
