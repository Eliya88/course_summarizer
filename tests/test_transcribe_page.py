import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.transcribe import Cluster  # noqa: E402
from ui import transcribe_page  # noqa: E402
from ui.state import AppState  # noqa: E402


def wait_for(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def opened_page(monkeypatch, answer):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(transcribe_page.Cluster, "load", classmethod(lambda cls: Cluster(host="gpu", folder="w")))
    monkeypatch.setattr(transcribe_page.Cluster, "problems", lambda self: [])
    monkeypatch.setattr(transcribe_page, "missing_tools", lambda: [])
    calls = []
    monkeypatch.setattr(transcribe_page, "cluster_status", lambda c: calls.append(c) or (answer, f"said {answer}"))
    page = transcribe_page.TranscribePage(AppState())
    page.check_cluster()
    wait_for(lambda: not page.checking)
    return page, calls


def test_opening_the_page_checks_the_cluster_and_says_what_it_found(monkeypatch):
    page, calls = opened_page(monkeypatch, "settingup")
    assert len(calls) == 1
    assert page.cluster.kind == "info" and page.cluster.text.text() == "said settingup"
    page.check_cluster()  # opened again right away: no second check
    assert len(calls) == 1

    page, _ = opened_page(monkeypatch, "nomodel")
    assert page.cluster.kind == "warning"
    page, _ = opened_page(monkeypatch, "ok")
    assert page.cluster.kind == "success"


def test_no_check_until_transcription_is_set_up(monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(transcribe_page.Cluster, "load", classmethod(lambda cls: Cluster()))
    monkeypatch.setattr(transcribe_page, "cluster_status", lambda c: 1 / 0)
    page = transcribe_page.TranscribePage(AppState())
    page.check_cluster()
    assert page.cluster.kind == "warning" and "Set up transcription first" in page.cluster.text.text()
    assert not page.checking
