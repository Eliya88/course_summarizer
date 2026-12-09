"""What the pages share: the courses folder, navigation, notifications, and running work off the UI thread."""
from __future__ import annotations

import os
import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFileDialog, QWidget

from src import settings

from .i18n import t


class AppState(QObject):
    base_changed = Signal(str)
    key_changed = Signal()
    navigate = Signal(str)  # a page's name: "summarize", "transcribe" or "settings"

    def __init__(self) -> None:
        super().__init__()
        saved = settings.get("base") or ""
        self._base = os.path.normpath(saved) if saved else ""
        self.notify: Callable[[str, str], None] = lambda title, text: None  # set by the main window

    @property
    def base(self) -> str:
        return self._base

    def set_base(self, path: str) -> None:
        path = os.path.normpath(path) if path else ""
        if path != self._base:
            self._base = path
            settings.save(base=path)
            self.base_changed.emit(path)

    def choose_base(self, parent: QWidget) -> None:
        path = QFileDialog.getExistingDirectory(parent, t("Choose your courses folder"), self._base)
        if path:
            self.set_base(path)


class _Call(QObject):
    done = Signal(object)


_running: set[_Call] = set()


def in_thread(fn: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
    """Run fn() in a background thread and hand its result (or the exception it raised) to on_done on the UI thread."""
    call = _Call()
    _running.add(call)

    def finish(result) -> None:
        _running.discard(call)
        on_done(result)

    call.done.connect(finish)

    def work() -> None:
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001 - shown to the user, never lost in a thread
            result = e
        call.done.emit(result)

    threading.Thread(target=work, daemon=True).start()
