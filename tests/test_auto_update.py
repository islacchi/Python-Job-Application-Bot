"""Tests for downloading and verifying installer updates."""

from __future__ import annotations

import hashlib
from threading import Event

import pytest

from app import auto_update
from app.updates import ReleaseAsset, UpdateInfo


def make_info(version="2.0.0", assets=()) -> UpdateInfo:
    return UpdateInfo(version=version, url="https://example.test/release", assets=tuple(assets))


def test_installer_asset_matches_version():
    asset = ReleaseAsset("JobApplyBot-Setup-2.0.0.exe", "https://dl/installer")
    info = make_info(assets=(asset,))
    assert auto_update.installer_asset(info) == asset
    other = make_info(version="2.0.1", assets=(asset,))
    assert auto_update.installer_asset(other) is None


def test_parse_checksum():
    name = "JobApplyBot-Setup-2.0.0.exe"
    digest = "a" * 64
    assert auto_update.parse_checksum(f"{digest}  {name}\n", name) == digest
    assert auto_update.parse_checksum(digest + "\n", name) == digest
    assert auto_update.parse_checksum("b" * 64 + "  other.exe\n", name) is None
    assert auto_update.parse_checksum("not a checksum", name) is None


def test_expected_sha256_from_asset_digest():
    digest = "b" * 64
    asset = ReleaseAsset("installer.exe", "https://dl", f"sha256:{digest}")
    assert auto_update.expected_sha256(make_info(assets=(asset,)), asset) == digest


def test_expected_sha256_from_checksum_asset(monkeypatch):
    name = "JobApplyBot-Setup-2.0.0.exe"
    digest = "c" * 64
    asset = ReleaseAsset(name, "https://dl/installer")
    checksums = ReleaseAsset("checksums.txt", "https://dl/checksums")
    info = make_info(assets=(asset, checksums))
    monkeypatch.setattr(auto_update, "_download_text", lambda url: f"{digest}  {name}\n")
    assert auto_update.expected_sha256(info, asset) == digest


def test_download_and_verify(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"installer bytes" * 1000)
    expected = hashlib.sha256(source.read_bytes()).hexdigest()
    seen = []
    target = auto_update.download_and_verify(
        source.as_uri(),
        tmp_path / "out" / "installer.exe",
        expected,
        on_progress=lambda done, total: seen.append(done),
    )
    assert target.read_bytes() == source.read_bytes()
    assert seen and seen[-1] == source.stat().st_size
    assert not list((tmp_path / "out").glob("*.part"))


def test_download_and_verify_rejects_bad_checksum(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        auto_update.download_and_verify(source.as_uri(), tmp_path / "out.exe", "0" * 64)
    assert not (tmp_path / "out.exe").exists()
    assert not list(tmp_path.glob("*.part"))


def test_download_and_verify_cancel(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"x" * 10000)
    cancel = Event()
    cancel.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        auto_update.download_and_verify(
            source.as_uri(), tmp_path / "out.exe", None, cancel=cancel
        )


def test_download_update_requires_checksum(tmp_path):
    info = make_info()
    asset = ReleaseAsset("JobApplyBot-Setup-2.0.0.exe", "https://dl/installer")
    with pytest.raises(ValueError, match="checksum"):
        auto_update.download_update(info, asset, folder=tmp_path)


def test_can_auto_update(monkeypatch):
    monkeypatch.setattr(auto_update.sys, "platform", "win32")
    monkeypatch.setattr(auto_update.paths, "is_frozen", lambda: True)
    monkeypatch.setattr(auto_update.paths, "is_portable", lambda: False)
    assert auto_update.can_auto_update()
    monkeypatch.setattr(auto_update.paths, "is_portable", lambda: True)
    assert not auto_update.can_auto_update()
    monkeypatch.setattr(auto_update.paths, "is_frozen", lambda: False)
    assert not auto_update.can_auto_update()


def test_installer_command():
    command = auto_update.installer_command("setup.exe")
    assert command[0] == "setup.exe"
    assert "/SILENT" in command
    assert "/CLOSEAPPLICATIONS" in command
    assert "/RESTARTAPPLICATIONS" in command


def test_sha256_file(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"data")
    assert auto_update.sha256_file(path) == hashlib.sha256(b"data").hexdigest()
