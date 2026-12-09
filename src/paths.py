"""Where the app finds its bundled files and keeps its own data.

From source, everything stays in the repo (data in the gitignored output/).
In the installed app (a PyInstaller build, sys.frozen), bundled files sit in
the install folder and data goes to %LOCALAPPDATA%\\Course Summarizer on Windows
(~/Library/Application Support/Course Summarizer on a Mac), since the install
folder may not be writable and is replaced on every update.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "Course Summarizer"
REPO = Path(__file__).resolve().parent.parent
FROZEN = bool(getattr(sys, "frozen", False))
CLI_NAME = "course-summarizer-cli"  # the installed app's command-line twin, which runs main.py


def is_mac() -> bool:
    return sys.platform == "darwin"


def cli_exe() -> str:
    """The CLI's file name: course-summarizer-cli.exe on Windows, no extension on a Mac."""
    return CLI_NAME if is_mac() else CLI_NAME + ".exe"


def resource(rel: str) -> Path:
    """A file shipped with the app: fonts, the cluster scripts, the icon."""
    return Path(getattr(sys, "_MEIPASS", REPO)) / rel


def data_dir() -> Path:
    """Settings, logs and every course's cache. COURSE_SUMMARIZER_DATA overrides it."""
    if override := os.environ.get("COURSE_SUMMARIZER_DATA"):
        d = Path(override)
    elif FROZEN and is_mac():
        d = Path.home() / "Library" / "Application Support" / APP_NAME
    elif FROZEN:
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    else:
        d = REPO / "output"
    d.mkdir(parents=True, exist_ok=True)
    return d


def summary_command() -> list[str]:
    """The command that runs main.py, to which the UI appends main.py's arguments."""
    if FROZEN:
        return [str(Path(sys.executable).with_name(cli_exe()))]
    # pythonw has no console of its own: run the child with python.exe so its output reaches the pipe
    python = Path(sys.executable).with_name("python.exe")
    return [str(python if python.exists() else Path(sys.executable)), "-u", str(REPO / "main.py")]


def open_path(target) -> None:
    """Opens a file, folder or web address the way a double-click would."""
    if sys.platform == "win32":
        os.startfile(target)
    else:
        subprocess.Popen(["open" if is_mac() else "xdg-open", str(target)])


def reveal(path) -> None:
    """Shows the file selected in Explorer (Windows) or Finder (Mac)."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif is_mac():
        subprocess.Popen(["open", "-R", str(path)])
    else:
        open_path(Path(path).parent)
