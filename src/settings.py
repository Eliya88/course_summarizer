"""The app's settings file: the courses folder, the last course, cluster settings, window state.

It lives in the app's data folder (src/paths.py), never in the repo.
"""
from __future__ import annotations

import json
from pathlib import Path

from .paths import data_dir

SETTINGS: Path = data_dir() / "app_settings.json"


def load() -> dict:
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key: str, default=None):
    return load().get(key, default)


def save(**changes) -> None:
    """Updates the given keys, keeping the rest."""
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(load() | changes, ensure_ascii=False, indent=1), encoding="utf-8")
