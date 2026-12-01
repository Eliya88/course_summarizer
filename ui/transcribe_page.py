"""The Transcribe page: list a course's recordings with no subtitles and transcribe them on the cluster."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QMessageBox, QProgressBar, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from src import settings
from src.transcribe import GIVE_UP, Cluster, TranscribeRun, ensure_transcripts, missing_tools, pending

from . import theme
from .state import AppState
from .widgets import Card, CourseCombo, RunPanel, button, field, label, row


class _Bridge(QObject):
    event = Signal(int, str, object)  # row, status, fraction or None
    done = Signal()


class TranscribePage(QWidget):
    name, title = "transcribe", "Transcribe"
    subtitle = "Turn lecture recordings (L1.mp4, L2.m4a, L3.mp3, …) into subtitles and transcripts on your GPU cluster."

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.videos: list[Path] = []
        self.job: TranscribeRun | None = None
        self.bridge = _Bridge()
        self.bridge.event.connect(self._event)
        self.bridge.done.connect(self._finished)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        source = Card("Source")
        self.course = CourseCombo(lambda: state.base)
        self.course.set_course(settings.get("transcribe_course", ""))
        self.course.currentTextChanged.connect(lambda _: self._scan())
        state.base_changed.connect(lambda _: (self.course.set_course(""), self._scan()))
        source.body.addLayout(field("Course", row(self.course, button("Scan", icon="", on_click=self._scan)),
                                    "The course whose lecture recordings to transcribe. Every recording in it with "
                                    "no .srt beside it is listed below. Its .srt lands next to it, and the "
                                    "transcript in Recordings/Transcripts, where Summarize picks it up."))
        source.body.addLayout(row(button("Cluster settings", "link", lambda: state.navigate.emit("settings"),
                                         icon=""), None))
        lay.addWidget(source)

        lectures = Card()
        self.count = label("", tone="muted")
        lectures.body.addLayout(row(label("Lectures", "section"), None, self.count))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["LECTURE", "STATUS", "PROGRESS"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.verticalHeader().setDefaultSectionSize(40)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 150)
        self.table.setMinimumHeight(220)
        lectures.body.addWidget(self.table)
        self.empty = label("", tone="muted")
        self.empty.setAlignment(Qt.AlignCenter)
        lectures.body.addWidget(self.empty)
        lay.addWidget(lectures)

        self.panel = RunPanel("Transcribe")
        self.panel.run_btn.clicked.connect(self.start)
        self.panel.stop_btn.clicked.connect(self.stop)
        self.panel.set_progress(0, "")
        lay.addWidget(self.panel)
        lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._tick)
        self._scan()

    def busy(self) -> bool:
        return self.job is not None

    def _folder(self) -> Path | None:
        name = self.course.currentText()
        folder = Path(self.state.base, name)
        return folder if self.state.base and name and folder.is_dir() else None

    def _scan(self) -> None:
        if self.job:  # the list is the run's progress; keep it until the run ends
            return
        folder = self._folder()
        self.videos = pending(folder) if folder else []
        self.table.setRowCount(0)
        self.bars: list[QProgressBar] = []
        for i, video in enumerate(self.videos):
            self.table.insertRow(i)
            self.table.setItem(i, 0, QTableWidgetItem(str(video.relative_to(folder))))
            self.table.setItem(i, 1, QTableWidgetItem("Waiting"))
            cell = QWidget()
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(10, 0, 14, 0)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            cl.addWidget(bar)
            self.table.setCellWidget(i, 2, cell)
            self.bars.append(bar)
        self.table.setVisible(bool(self.videos))
        self.empty.setVisible(not self.videos)
        self.empty.setText("Every recording in this course already has subtitles." if folder else
                           "Choose a course to see its recordings.")
        self.count.setText(f"{len(self.videos)} to transcribe" if folder else "")
        self.panel.set_progress(0, "", "")
        self.panel.percent.setText("")
        if self.course.currentText():
            settings.save(transcribe_course=self.course.currentText())

    def start(self) -> None:
        if self.job:
            return
        self.panel.banner.hide()
        self._scan()
        if folder := self._folder():
            ensure_transcripts(folder)
        if not self.videos:
            self.panel.banner.show_message("info", "Choose a course first." if not self._folder() else
                                           "Every recording in this course already has subtitles.")
            return
        cluster = Cluster.load()  # fixed for the run, whatever Settings does meanwhile
        if problems := missing_tools() + cluster.problems():
            self.panel.banner.show_message("warning", "Set up transcription first:\n" + "\n".join(problems),
                                           [("Open Settings", lambda: self.state.navigate.emit("settings"))])
            return
        self.rows = {i: ["Waiting", 0.0, time.monotonic()] for i in range(len(self.videos))}
        self.started = time.monotonic()
        self.job = TranscribeRun(self.videos, cluster, self.bridge.event.emit)
        self.panel.running(True)
        self.panel.set_status("Running", "accent")
        job = self.job

        def work() -> None:
            job.run()
            self.bridge.done.emit()

        threading.Thread(target=work, daemon=True).start()
        self.timer.start()
        self._tick()

    def _event(self, i: int, status: str, fraction) -> None:
        if not self.job:
            return
        old = self.rows[i]
        t0 = old[2] if status == old[0] else time.monotonic()  # the bar moved, the step didn't
        self.rows[i] = [status, old[1] if fraction is None else fraction, t0]

    def _tick(self) -> None:
        now = time.monotonic()
        for i, (status, fraction, t0) in self.rows.items():
            elapsed = int(now - t0)
            text = status if status.startswith(("Waiting", "Done", "Failed", "Stopped")) else \
                f"{status}  ·  {elapsed // 60}:{elapsed % 60:02d}"
            item = self.table.item(i, 1)
            item.setText(text)
            item.setForeground(QColor(theme.T["success" if status.startswith("Done") else
                                                       "danger" if status.startswith(("Failed", "Connection"))
                                                       else "text"]))
            self.bars[i].setValue(int(fraction * 1000))
            state = "done" if status.startswith("Done") else "failed" if status.startswith("Failed") else ""
            if self.bars[i].property("state") != state:
                theme.restyle(self.bars[i], state=state)
        value = sum(r[1] for r in self.rows.values()) / len(self.rows)
        done = sum(r[0].startswith("Done") for r in self.rows.values())
        self.panel.set_progress(value, f"{done} of {len(self.rows)} transcribed")
        if self.job:
            s = int(now - self.started)
            self.panel.set_status(f"Running  ·  {s // 60}:{s % 60:02d}", "accent")
            lost = any(r[0].startswith("Connection lost") for r in self.rows.values())
            if lost and not self.panel.banner.isVisible():
                self.panel.banner.show_message("warning", "Lost the connection to the cluster. Check the VPN; the app "
                                                          f"keeps retrying for {GIVE_UP // 60} minutes.")
            elif not lost and self.panel.banner.isVisible() and self.panel.banner.kind == "warning":
                self.panel.banner.hide()

    def _finished(self) -> None:
        job, self.job = self.job, None
        self.timer.stop()
        self._tick()
        self.panel.running(False)
        if job.stopped:
            self.panel.set_status("Stopped", "muted")
        elif job.errors:
            self.panel.set_status(f"{len(job.errors)} failed", "danger")
            details = "\n\n".join(f"{Path(v).name}:\n{e}" for v, e in job.errors.items())
            self.panel.banner.show_message(
                "error", f"{len(job.errors)} of {len(self.rows)} lectures failed. Press Transcribe to try them again.",
                [("Details", lambda: self._details(details))])
            self.state.notify("Transcription finished", f"{len(job.errors)} lecture(s) failed")
        else:
            self.panel.set_status("Done", "success")
            self.panel.set_progress(1.0, f"{len(self.rows)} of {len(self.rows)} transcribed", "done")
            self.state.notify("Transcription finished", f"{len(self.rows)} lecture(s) transcribed")

    def _details(self, text: str) -> None:
        box = QMessageBox(QMessageBox.Warning, "Transcription", "Some lectures failed.", QMessageBox.Ok, self)
        box.setDetailedText(text)
        box.exec()

    def stop(self) -> None:
        if self.job:
            self.job.stop()

    def shutdown(self) -> None:
        self.stop()
