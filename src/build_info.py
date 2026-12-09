"""Which commit this copy of the app was built from, so it can tell whether master has something newer.

packaging/build.ps1 writes src/_build.py (COMMIT, DATE, DIRTY) before PyInstaller packs the app; git
ignores that file. Run from source, the checkout itself says: `git rev-parse HEAD`.
"""
from __future__ import annotations

import subprocess

from .paths import FROZEN, REPO

try:
    from ._build import COMMIT as _COMMIT, DATE as _DATE, DIRTY as _DIRTY
except ImportError:
    _COMMIT, _DATE, _DIRTY = "", "", False

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def git(*args: str, timeout: float = 15) -> subprocess.CompletedProcess:
    """git in the repo this code runs from (source runs only)."""
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)


def _git_out(*args: str) -> str:
    try:
        proc = git(*args)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def commit() -> str:
    """The full commit hash, or "" when it isn't known (a build made outside git)."""
    return _COMMIT if FROZEN else _git_out("rev-parse", "HEAD")


def date() -> str:
    """When the build was made (installed app) or the checkout's commit was made (source), ISO 8601."""
    return _DATE if FROZEN else _git_out("log", "-1", "--format=%cI")


def dirty() -> bool:
    """Built (or running) with changes that aren't committed."""
    return _DIRTY if FROZEN else bool(_git_out("status", "--porcelain", "--untracked-files=no"))


def describe() -> str:
    """"abc1234 (2026-12-09)", for Settings and the sidebar; "unknown" when there's no commit."""
    sha = commit()
    if not sha:
        return "unknown"
    text = sha[:7] + (" + local changes" if dirty() else "")
    return f"{text} ({date()[:10]})" if date() else text
