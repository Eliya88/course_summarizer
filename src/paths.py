"""Where the app finds its bundled files and keeps its own data.

From source, everything stays in the repo (data in the gitignored output/).
In the installed app (a PyInstaller build, sys.frozen), bundled files sit in
the install folder and data goes to %LOCALAPPDATA%\\Course Summarizer, since
the install folder may not be writable and is replaced on every update.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Course Summarizer"
REPO = Path(__file__).resolve().parent.parent
FROZEN = bool(getattr(sys, "frozen", False))
CLI_EXE = "course-summarizer-cli.exe"  # the installed app's command-line twin, which runs main.py


def resource(rel: str) -> Path:
    """A file shipped with the app: fonts, the cluster scripts, the icon."""
    return Path(getattr(sys, "_MEIPASS", REPO)) / rel


def data_dir() -> Path:
    """Settings, logs and every course's cache. COURSE_SUMMARIZER_DATA overrides it."""
    if override := os.environ.get("COURSE_SUMMARIZER_DATA"):
        d = Path(override)
    elif FROZEN:
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    else:
        d = REPO / "output"
    d.mkdir(parents=True, exist_ok=True)
    return d


def summary_command() -> list[str]:
    """The command that runs main.py, to which the UI appends main.py's arguments."""
    if FROZEN:
        return [str(Path(sys.executable).with_name(CLI_EXE))]
    # pythonw has no console of its own: run the child with python.exe so its output reaches the pipe
    python = Path(sys.executable).with_name("python.exe")
    return [str(python if python.exists() else Path(sys.executable)), "-u", str(REPO / "main.py")]
