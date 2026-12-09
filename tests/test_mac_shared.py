"""The shared Qt app's Mac parts: the Keychain key, automatic updates, the menu bar's status line."""
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from src import api_key  # noqa: E402


def test_mac_key_is_saved_readable_by_any_app_and_never_on_the_command_line(monkeypatch):
    calls = []
    saved = {}

    def fake(*args, stdin=None):
        calls.append((args, stdin))
        if args[0] == "-i":
            saved["key"] = stdin.split('-w "')[1].split('"')[0]
        out = saved.get("key", "") if args[0] == "find-generic-password" else ""
        return SimpleNamespace(returncode=0 if out or args[0] != "find-generic-password" else 44, stdout=out, stderr="")

    monkeypatch.setattr(api_key, "MAC", True)
    monkeypatch.setattr(api_key, "_security", fake)
    api_key.save("sk-ant-api03-abc_DEF-123")
    add = next((a, s) for a, s in calls if a[0] == "-i")
    assert "-A" in add[1] and "sk-ant-api03-abc_DEF-123" not in " ".join(add[0])  # in stdin, not argv
    assert api_key.stored() == "sk-ant-api03-abc_DEF-123"
    with pytest.raises(RuntimeError):
        api_key.save('sk-ant" ; rm -rf ~ ; "')  # nothing that could break out of the quoted value


def _updates(busy_reason):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from src import updater
    from ui.updates import Updates
    u = Updates(busy=lambda: busy_reason[0], auto=False)
    u.result = updater.UpdateCheck(state="available", changes=[updater.Change(sha="abc1234", title="Faster PDFs", author="Eliya", date="")])
    u.state = "available"
    return u


def test_an_available_update_installs_itself_only_when_nothing_runs(monkeypatch, tmp_path):
    from src import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "app_settings.json")
    busy = ["A summary is running"]
    u = _updates(busy)
    applied = []
    monkeypatch.setattr(u, "apply", lambda: applied.append(True))
    later = []
    monkeypatch.setattr("ui.updates.QTimer.singleShot", lambda ms, fn: later.append(fn))

    u._install_when_idle()
    assert not applied and later  # waits, and looks again in a minute
    busy[0] = None
    later.pop()()
    assert applied == [True] and settings.get("updated_with") == ["Faster PDFs"]


def test_automatic_updates_can_be_turned_off(monkeypatch, tmp_path):
    from src import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "app_settings.json")
    settings.save(auto_update=False)
    u = _updates([None])
    applied = []
    monkeypatch.setattr(u, "apply", lambda: applied.append(True))
    u._install_when_idle()
    assert not applied


def test_menu_bar_status_line():
    from ui.menubar import MenuBar
    idle = SimpleNamespace(busy=lambda: False)
    summary = SimpleNamespace(busy=lambda: True, tracker=SimpleNamespace(value=lambda: 0.42, label="Writing topics 3–4"))
    updates = SimpleNamespace(state="idle", has_update=False, changes=[], step="")
    win = SimpleNamespace(pages={"summarize": summary, "transcribe": idle}, updates=updates)
    assert MenuBar.status_text(SimpleNamespace(win=win)) == "Summarizing 42%  ·  Writing topics 3–4"
    win.pages["summarize"] = idle
    updates.has_update, updates.changes = True, [1, 2, 3]
    assert MenuBar.status_text(SimpleNamespace(win=win)) == "Update available: 3 new changes"
