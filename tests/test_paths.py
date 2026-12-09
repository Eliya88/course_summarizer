import sys

import pytest

from src import api_key, paths


def test_data_dir_is_output_from_source_and_local_appdata_when_installed(monkeypatch, tmp_path):
    monkeypatch.delenv("COURSE_SUMMARIZER_DATA", raising=False)
    assert paths.data_dir() == paths.REPO / "output"
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_dir() == tmp_path / "Course Summarizer" and (tmp_path / "Course Summarizer").is_dir()


def test_installed_app_runs_main_through_its_cli_exe(monkeypatch, tmp_path):
    assert paths.summary_command()[-1].endswith("main.py")
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Course Summarizer.exe"))
    monkeypatch.setattr(sys, "platform", "win32")
    assert paths.summary_command() == [str(tmp_path / "course-summarizer-cli.exe")]
    monkeypatch.setattr(sys, "platform", "darwin")  # Course Summarizer.app/Contents/MacOS holds both
    assert paths.summary_command() == [str(tmp_path / "course-summarizer-cli")]


def test_installed_mac_app_keeps_its_data_in_application_support(monkeypatch, tmp_path):
    monkeypatch.delenv("COURSE_SUMMARIZER_DATA", raising=False)
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path)
    assert paths.data_dir() == tmp_path / "Library" / "Application Support" / "Course Summarizer"


def test_open_and_reveal_use_finder_on_a_mac(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(paths.subprocess, "Popen", lambda args, **kw: calls.append(args))
    paths.open_path("/x/summary.pdf")
    paths.reveal("/x/summary.pdf")
    assert calls == [["open", "/x/summary.pdf"], ["open", "-R", "/x/summary.pdf"]]


def test_api_key_prefers_the_environment_then_the_saved_one(monkeypatch):
    monkeypatch.setattr(api_key, "stored", lambda: "saved-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    assert api_key.get() == "env-key"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert api_key.get() == "saved-key"
