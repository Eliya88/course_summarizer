"""The Summarize page's chapter list: every lecture the course folder has (src/course_scan.py), which of
them the Lectures box picks, a click to pick or drop one, and each chapter's step while a run goes."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLineEdit, QTableWidget, QTableWidgetItem

from src.config import parse_range, range_label
from src.course_scan import Chapter, CourseScan

from . import theme
from .i18n import t, tx
from .widgets import Card, button, label, row

ROW_H = 34


def picked(spec: str, last: int) -> set[int] | None:
    """The lecture numbers the Lectures box picks: None when it's empty (all of them), an empty set when
    it can't be read. Read like main.py --lectures reads it."""
    if not spec.strip():
        return None
    try:
        return set(parse_range(spec, last))
    except ValueError:
        return set()


def toggle(spec: str, numbers: list[int], n: int) -> str:
    """The Lectures box after clicking lecture n: "1-2,5"; empty when that's every lecture (or none)."""
    every = set(numbers)
    now = picked(spec, max(numbers, default=0))
    now = (set(every) if now is None else now) ^ {n}
    now &= every
    return "" if not now or now == every else range_label(sorted(now))[1:]


def _mark(kind: str) -> QIcon:
    """A round mark: "picked" (filled, ✓), "done" (green, ✓), "running" (a ring with a dot), "off" (a ring)."""
    ratio, size = 2, 18
    pix = QPixmap(size * ratio, size * ratio)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(ratio, ratio)
    color = QColor(theme.T["success" if kind == "done" else "faint" if kind == "off" else "accent"])
    box = QRectF(2, 2, size - 4, size - 4)
    if kind in ("picked", "done"):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(box)
        p.setPen(QPen(QColor(theme.T["on_accent"]), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([box.topLeft() + d for d in (QPointF(3.5, 7.5), QPointF(6, 10), QPointF(10.5, 4.5))])
    else:
        p.setPen(QPen(color, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(box.adjusted(0.8, 0.8, -0.8, -0.8))
        if kind == "running":
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(box.center(), 3, 3)
    p.end()
    pix.setDevicePixelRatio(ratio)
    return QIcon(pix)


class ChapterList(Card):
    def __init__(self, lectures: QLineEdit) -> None:
        super().__init__()
        self.lectures = lectures  # the Lectures box this list reads and writes
        self.scan: CourseScan | None = None
        self.with_exercises = False
        self.running = False
        self.progress: dict[str, object] = {}  # unit name -> src.progress.Chapter, during a run
        self.rows: list[Chapter] = []
        self.hint = label(t("Click a lecture to leave it out or put it back."), "hint")
        self.all_btn = button(t("Select all"), "link", self._select_all)
        self.body.addLayout(row(label(t("Chapters"), "section"), self.hint, None, self.all_btn, spacing=12))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "#", t("LECTURE"), t("STATUS")])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.verticalHeader().setDefaultSectionSize(ROW_H)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeading | Qt.AlignVCenter)
        for col, width in ((0, 40), (1, 46), (3, 200)):
            head.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.cellClicked.connect(self._clicked)
        self.body.addWidget(self.table)
        self.empty = label(t("Choose a course to see its lectures."), tone="muted")
        self.body.addWidget(self.empty)
        lectures.textChanged.connect(lambda _: self.refresh())
        theme.notifier.changed.connect(self.refresh)
        self.set_scan(None)

    # -- what's listed --------------------------------------------------------------------------------------
    def set_scan(self, scan: CourseScan | None) -> None:
        self.scan = scan
        self.progress = {}  # a new look at the folder: the last run's marks give way to "Summarized"
        self._fill()

    def set_exercises(self, on: bool) -> None:
        self.with_exercises = on
        self._fill()

    def set_running(self, on: bool) -> None:
        self.running = on
        if on:
            self.progress = {}
        self.refresh()

    def show_progress(self, chapters: dict) -> None:
        """src.progress.Progress.chapters: each running chapter, matched to its row by name."""
        self.progress = {c.name: c for c in chapters.values() if c.name}
        self.refresh()

    def _fill(self) -> None:
        scan = self.scan
        self.rows = list(scan.lectures) if scan else []
        # main.py runs exercises only with Include exercises, and (having no lecture number) not in a range.
        if scan and self.with_exercises and picked(self.lectures.text(), scan.last) is None:
            self.rows += scan.exercises
        self.table.setRowCount(len(self.rows))
        for i, ch in enumerate(self.rows):
            number = QTableWidgetItem(str(ch.number) if ch.number and not ch.exercise else "")
            for col, item in ((0, QTableWidgetItem()), (1, number), (2, QTableWidgetItem(ch.name)),
                              (3, QTableWidgetItem())):
                self.table.setItem(i, col, item)
        self.table.setFixedHeight(self.table.horizontalHeader().height() + 4 + ROW_H * min(len(self.rows), 12))
        self.table.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self.empty.setText(t("No lectures found in this course yet.") if scan else t("Choose a course to see its lectures."))
        self.refresh()

    # -- marks ----------------------------------------------------------------------------------------------
    def refresh(self) -> None:
        if not self.rows or self.table.rowCount() != len(self.rows):
            self.all_btn.hide()
            return
        if (self.with_exercises and self.scan and self.scan.exercises
                and (picked(self.lectures.text(), self.scan.last) is None) != (len(self.rows) > len(self.scan.lectures))):
            self._fill()  # a range came or went: exercises come and go with it
            return
        wanted = picked(self.lectures.text(), self.scan.last)
        self.all_btn.setVisible(wanted is not None and not self.running)
        self.hint.setVisible(not self.running)
        transcript = theme.glyph("", theme.T["muted"], 14)
        for i, ch in enumerate(self.rows):
            on = ch.exercise or wanted is None or ch.number in wanted
            run = self.progress.get(ch.name)
            kind = ("done" if run.done else "running") if run else ("picked" if on else "off")
            self.table.item(i, 0).setIcon(_mark(kind))
            name = self.table.item(i, 2)
            name.setIcon(transcript if ch.transcript else QIcon())
            status = self.table.item(i, 3)
            if run:
                text, tone = (t("Done"), "success") if run.done else (tx(run.label), "accent")
            elif self.running:
                text, tone = "", "muted"
            else:
                text, tone = (t("Summarized (free)") if ch.cached and on else "", "muted")
            status.setText(text)
            status.setForeground(QColor(theme.T[tone]))
            faded = QColor(theme.T["text" if on or self.running else "faint"])
            for col in (1, 2):
                self.table.item(i, col).setForeground(faded)
            font = QFont(name.font())
            font.setBold(bool(run and not run.done))
            name.setFont(font)
            clickable = ch.number is not None and not ch.exercise and not self.running
            tip = [ch.file] if ch.file else [t("A transcript with no slides")]
            tip += [t("A transcript of its recording is used too.")] if ch.transcript and ch.file else []
            tip += [(t("Click to leave it out.") if on else t("Click to summarize it."))] if clickable else []
            name.setToolTip("\n".join(tip))

    def _clicked(self, r: int, _c: int) -> None:
        if self.running or not self.scan or r >= len(self.rows):
            return
        ch = self.rows[r]
        if ch.exercise or ch.number is None:
            return
        self.lectures.setText(toggle(self.lectures.text(), self.scan.numbers, ch.number))

    def _select_all(self) -> None:
        self.lectures.setText("")
