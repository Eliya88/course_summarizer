import sys

import pytest

from src import api_key, paths


def test_data_dir_is_output_from_source_and_local_appdata_when_installed(monkeypatch, tmp_path):
    monkeypatch.delenv("COURSE_SUMMARIZER_DATA", raising=False)
    assert paths.data_dir() == paths.REPO / "output"
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_dir() == tmp_path / "Course Summarizer" and (tmp_path / "Course Summarizer").is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows path only splits into folder and name on Windows")
def test_installed_app_runs_main_through_its_cli_exe(monkeypatch):
    assert paths.summary_command()[-1].endswith("main.py")
    monkeypatch.setattr(paths, "FROZEN", True)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\Course Summarizer\Course Summarizer.exe")
    assert paths.summary_command() == [r"C:\Apps\Course Summarizer\course-summarizer-cli.exe"]


def test_api_key_prefers_the_environment_then_the_saved_one(monkeypatch):
    monkeypatch.setattr(api_key, "stored", lambda: "saved-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    assert api_key.get() == "env-key"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert api_key.get() == "saved-key"
