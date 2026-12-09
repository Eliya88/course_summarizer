"""The shared Qt app's Mac parts: the Keychain key, automatic updates, the menu bar's status line."""
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from src import api_key  # noqa: E402


def test_mac_key_is_saved_through_security_and_never_on_the_command_line(monkeypatch):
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
    assert "-A" not in add[1].split() and "sk-ant-api03-abc_DEF-123" not in " ".join(add[0])  # in stdin, not argv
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
    monkeypatch.setenv("COURSE_SUMMARIZER_PYTHON", "python")  # the Mac app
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


def test_automatic_updates_are_on_by_default_only_in_the_mac_app(monkeypatch, tmp_path):
    """On Windows (the installer) and in a source checkout the user picks when to update."""
    from src import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "app_settings.json")
    u = _updates([None])
    monkeypatch.delenv("COURSE_SUMMARIZER_PYTHON", raising=False)
    assert not u.automatic
    monkeypatch.setenv("COURSE_SUMMARIZER_PYTHON", "python")
    assert u.automatic
    settings.save(auto_update=True)
    monkeypatch.delenv("COURSE_SUMMARIZER_PYTHON")
    assert u.automatic  # turned on in Settings: anywhere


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


def test_a_merged_branch_checkout_moves_onto_master_only_in_the_mac_app(tmp_path, monkeypatch):
    """The Mac app's clone was on a feature branch for a test build; once that branch is merged, the
    next update moves it onto master instead of refusing."""
    import subprocess
    from src import build_info, paths, updater

    def run(*args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    remote, clone = tmp_path / "remote.git", tmp_path / "clone"
    run("init", "-q", "--bare", "-b", "master", str(remote), cwd=tmp_path)
    run("clone", "-q", str(remote), str(clone), cwd=tmp_path)
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        run("config", k, v, cwd=clone)
    (clone / "requirements.txt").write_text("")
    run("add", ".", cwd=clone); run("commit", "-qm", "base", cwd=clone); run("push", "-q", "origin", "HEAD:master", cwd=clone)
    run("checkout", "-qb", "feat/x", cwd=clone)
    (clone / "f.txt").write_text("x")
    run("add", ".", cwd=clone); run("commit", "-qm", "feature", cwd=clone)
    run("push", "-q", "origin", "HEAD:master", cwd=clone)  # "merged"

    monkeypatch.setattr(build_info, "REPO", clone)
    monkeypatch.setattr(paths, "REPO", clone)
    # no real pip run (git goes through build_info, which has its own subprocess)
    monkeypatch.setattr(updater, "subprocess", SimpleNamespace(
        run=lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""), DEVNULL=subprocess.DEVNULL))
    steps = []
    # A working checkout (not the Mac app's clone) is never switched, merged or not
    monkeypatch.delenv("COURSE_SUMMARIZER_PYTHON", raising=False)
    with pytest.raises(RuntimeError, match="on branch feat/x"):
        updater.update_source(steps.append)

    monkeypatch.setenv("COURSE_SUMMARIZER_PYTHON", "python")
    updater.update_source(steps.append)
    head = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=clone, capture_output=True, text=True)
    assert head.stdout.strip() == "master" and any("Moving from feat/x" in s for s in steps)

    # A branch with work master doesn't have is never moved
    run("checkout", "-qb", "feat/y", cwd=clone)
    (clone / "g.txt").write_text("y")
    run("add", ".", cwd=clone); run("commit", "-qm", "unmerged", cwd=clone)
    with pytest.raises(RuntimeError, match="on branch feat/y"):
        updater.update_source(steps.append)
