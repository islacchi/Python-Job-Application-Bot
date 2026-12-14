"""Tests for OS-keychain credential storage (with a fake keyring)."""

from __future__ import annotations

import os

from app import credentials


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        self.store[(service, name)] = value

    def delete_password(self, service, name):
        if (service, name) not in self.store:
            raise KeyError(name)
        del self.store[(service, name)]


def test_set_get_delete_secret(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr(credentials, "_keyring", lambda: fake)

    assert credentials.get_secret("GEMINI_API_KEY") is None
    assert credentials.set_secret("GEMINI_API_KEY", "abc")
    assert credentials.get_secret("GEMINI_API_KEY") == "abc"
    assert credentials.set_secret("GEMINI_API_KEY", "xyz")
    assert credentials.get_secret("GEMINI_API_KEY") == "xyz"
    assert credentials.delete_secret("GEMINI_API_KEY")
    assert credentials.get_secret("GEMINI_API_KEY") is None
    # Deleting a missing secret is not an error.
    assert credentials.delete_secret("GEMINI_API_KEY")


def test_load_into_environment_does_not_override(monkeypatch):
    fake = FakeKeyring()
    fake.store[(credentials.SERVICE, "GEMINI_API_KEY")] = "from-keyring"
    fake.store[(credentials.SERVICE, "GMAIL_APP_PASSWORD")] = "pw-keyring"
    monkeypatch.setattr(credentials, "_keyring", lambda: fake)
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)

    loaded = credentials.load_into_environment()
    assert os.environ["GEMINI_API_KEY"] == "from-env"
    assert os.environ["GMAIL_APP_PASSWORD"] == "pw-keyring"
    assert loaded == ["GMAIL_APP_PASSWORD"]


def test_unavailable_backend(monkeypatch):
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    assert credentials.backend_name() is None
    assert not credentials.available()
    assert credentials.get_secret("X") is None
    assert not credentials.set_secret("X", "y")
