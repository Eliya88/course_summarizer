import hashlib

import pytest

from src import updater


def _release(tmp_path, data: bytes, **overrides) -> updater.Release:
    src = tmp_path / "src.exe"
    src.write_bytes(data)
    fields = dict(tag="v9.9.9", page="https://example.invalid", installer_url=src.as_uri(),
                  installer_name="CourseSummarizer-Setup-9.9.9.exe", size=len(data),
                  sha256=hashlib.sha256(data).hexdigest())
    return updater.Release(**{**fields, **overrides})


def test_parse_release_picks_the_installer_and_its_checksum():
    r = updater.parse_release({
        "tag_name": "v1.1.4", "html_url": "https://github.com/x/releases/tag/v1.1.4",
        "assets": [{"name": "notes.txt", "browser_download_url": "u0"},
                   {"name": "CourseSummarizer-Setup-1.1.4.exe", "browser_download_url": "u1",
                    "size": 102045265, "digest": "sha256:abc"}]}, "win32")
    assert (r.version, r.installer_url, r.size, r.sha256) == ("1.1.4", "u1", 102045265, "abc")
    assert updater.parse_release({"tag_name": "v2.0.0"}).installer_url == ""


def test_each_system_gets_its_own_download():
    data = {"tag_name": "v1.3.0", "assets": [
        {"name": "CourseSummarizer-Setup-1.3.0.exe", "browser_download_url": "win", "size": 1},
        {"name": "CourseSummarizer-1.3.0-mac.dmg", "browser_download_url": "mac", "size": 2,
         "digest": "sha256:def"}]}
    assert updater.parse_release(data, "win32").installer_url == "win"
    mac = updater.parse_release(data, "darwin")
    assert (mac.installer_url, mac.installer_name, mac.size, mac.sha256) == (
        "mac", "CourseSummarizer-1.3.0-mac.dmg", 2, "def")
    # A release from before the Mac build has nothing for a Mac: no Install update button.
    assert updater.parse_release({"tag_name": "v1.2.3", "assets": data["assets"][:1]}, "darwin").installer_url == ""


def test_on_a_mac_the_dmg_is_opened_in_finder(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(updater.sys, "platform", "darwin")
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: calls.append(args))
    updater.run_installer(tmp_path / "CourseSummarizer-1.3.0-mac.dmg")
    assert calls == [["open", str(tmp_path / "CourseSummarizer-1.3.0-mac.dmg")]]


def test_version_tuple_orders_releases():
    assert updater.version_tuple("v1.1.10") > updater.version_tuple("1.1.9")
    assert updater.version_tuple("nightly") == ()


def test_download_installer_checks_size_and_checksum(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    data = b"installer bytes" * 1000
    seen = []
    path = updater.download_installer(_release(tmp_path, data), lambda done, total: seen.append((done, total)))
    assert path.read_bytes() == data and seen[-1] == (len(data), len(data))

    with pytest.raises(RuntimeError, match="checksum"):
        updater.download_installer(_release(tmp_path, data, sha256="0" * 64))
    with pytest.raises(RuntimeError, match="incomplete"):
        updater.download_installer(_release(tmp_path, data, size=len(data) + 1))
    with pytest.raises(RuntimeError, match="stopped"):
        updater.download_installer(_release(tmp_path, data), cancelled=lambda: True)
    with pytest.raises(RuntimeError, match="no installer"):
        updater.download_installer(updater.Release("v9.9.9", "p"))
