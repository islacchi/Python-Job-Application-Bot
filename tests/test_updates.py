"""Tests for the optional update check."""

from __future__ import annotations

import json
import urllib.error

from app import updates


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_parse_and_compare_versions():
    assert updates.parse_version("v1.2.3") == (1, 2, 3)
    assert updates.parse_version("2.0") == (2, 0)
    assert updates.parse_version("") == (0,)
    assert updates.is_newer("1.3.0", "1.2.5")
    assert not updates.is_newer("1.2.5", "1.2.5")
    assert not updates.is_newer("1.2.4", "1.2.5")


def test_check_manifest(monkeypatch):
    payload = {"version": "9.9.9", "url": "https://example.test/dl", "notes": "New stuff"}
    monkeypatch.setattr(
        updates.urllib.request, "urlopen", lambda request, timeout: FakeResponse(payload)
    )
    info = updates.check_for_update("https://example.test/manifest.json")
    assert info is not None
    assert info.version == "9.9.9"
    assert info.url == "https://example.test/dl"
    assert info.notes == "New stuff"


def test_check_github_release_shape(monkeypatch):
    payload = {"tag_name": "v9.9.9", "html_url": "https://github.com/x/y", "body": "notes"}
    monkeypatch.setattr(
        updates.urllib.request, "urlopen", lambda request, timeout: FakeResponse(payload)
    )
    info = updates.check_for_update("https://api.github.test/latest")
    assert info.version == "9.9.9"
    assert info.url == "https://github.com/x/y"


def test_github_assets_are_parsed(monkeypatch):
    digest = "a" * 64
    payload = {
        "tag_name": "v9.9.9",
        "html_url": "https://github.com/x/y",
        "assets": [
            {
                "name": "JobApplyBot-Setup-9.9.9.exe",
                "browser_download_url": "https://dl/setup.exe",
                "digest": f"sha256:{digest}",
            }
        ],
    }
    monkeypatch.setattr(
        updates.urllib.request, "urlopen", lambda request, timeout: FakeResponse(payload)
    )
    info = updates.check_for_update("https://api.github.test/latest")
    assert info.assets[0].name == "JobApplyBot-Setup-9.9.9.exe"
    assert info.assets[0].url == "https://dl/setup.exe"
    assert info.assets[0].digest == f"sha256:{digest}"


def test_manifest_assets_are_parsed(monkeypatch):
    digest = "b" * 64
    payload = {
        "version": "9.9.9",
        "url": "https://example.test/release",
        "assets": [{"name": "x.exe", "url": "https://dl/x", "sha256": digest}],
    }
    monkeypatch.setattr(
        updates.urllib.request, "urlopen", lambda request, timeout: FakeResponse(payload)
    )
    info = updates.check_for_update("https://example.test/manifest.json")
    assert info.assets[0].digest == f"sha256:{digest}"


def test_no_update_when_same_or_older(monkeypatch):
    payload = {"version": updates.__dict__["__version__"]}
    monkeypatch.setattr(
        updates.urllib.request, "urlopen", lambda request, timeout: FakeResponse(payload)
    )
    assert updates.check_for_update("https://example.test/manifest.json") is None


def test_network_error_returns_none(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(updates.urllib.request, "urlopen", fail)
    assert updates.check_for_update("https://example.test/manifest.json") is None


def test_strict_mode_raises(monkeypatch):
    import pytest

    def fail(request, timeout):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(updates.urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError, match="offline"):
        updates.check_for_update("https://example.test/manifest.json", strict=True)


def test_update_url_default_and_override(monkeypatch):
    monkeypatch.delenv(updates.UPDATE_URL_ENV, raising=False)
    assert updates.update_url() == updates.DEFAULT_UPDATE_URL
    monkeypatch.setenv(updates.UPDATE_URL_ENV, "https://example.test/manifest.json")
    assert updates.update_url() == "https://example.test/manifest.json"
    monkeypatch.setenv(updates.UPDATE_URL_ENV, "off")
    assert updates.update_url() is None
