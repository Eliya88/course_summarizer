"""The Costs page: what the summaries cost, from the log main.py appends one line to per run
(<data folder>/usage_log.jsonl, written by src/usage.py), per course folder, like the Mac app's Costs tab."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGridLayout, QVBoxLayout, QWidget

from src.paths import data_dir, open_path, reveal

from . import theme
from .i18n import hebrew, t
from .state import AppState
from .widgets import Card, button, divider, label, row

CLOSED = "◂" if hebrew() else "▸"  # a run's details are folded: the arrow points along the text
CONSOLE_URL = "https://console.anthropic.com/settings/usage"
MODELS = {"claude-haiku-5-5": "Haiku 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "claude-opus-5-5": "Opus 5.5"}
STATUS = {"done": (t("Done"), "success"), "cancelled": (t("Cancelled"), "warning")}


def log_path() -> Path:
    return data_dir() / "usage_log.jsonl"


def read_log(path: Path) -> list[dict]:
    """The log's runs, newest first. A line that isn't a run (half written, or edited by hand) is skipped."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    runs = []
    for line in lines:
        try:
            run = json.loads(line)
        except ValueError:
            continue
        if isinstance(run, dict) and "cost_usd" in run:
            runs.append(run)
    return sorted(runs, key=lambda r: r.get("date", ""), reverse=True)


@dataclass
class CourseCost:
    dir: str
    name: str
    runs: list[dict] = field(default_factory=list)  # newest first

    @property
    def total(self) -> float:
        return sum(float(r.get("cost_usd") or 0) for r in self.runs)

    @property
    def last_pdf(self) -> str | None:
        return next((r["pdf"] for r in self.runs if r.get("status") == "done" and r.get("pdf")), None)


def by_course(runs: list[dict]) -> list[CourseCost]:
    """The runs grouped by course folder (two folders with the same name stay apart), costliest first.
    A course is named as its newest run names it."""
    courses: dict[str, CourseCost] = {}
    for r in sorted(runs, key=lambda r: r.get("date", ""), reverse=True):
        # Folders are case-insensitive on Windows and (usually) on a Mac.
        key = os.path.normpath(r.get("course_dir") or r.get("course") or "?").casefold()
        # the folder's own name, whichever system wrote the path (C:\\...\\NLP or /Users/.../NLP)
        name = r.get("course") or re.split(r"[\\/]", (r.get("course_dir") or "?").rstrip("\\/"))[-1]
        course = courses.setdefault(key, CourseCost(r.get("course_dir", ""), name))
        course.runs.append(r)
    return sorted(courses.values(), key=lambda c: c.total, reverse=True)


def totals(runs: list[dict]) -> dict:
    """spent, summaries (finished runs), courses, average (spent per finished summary; None before the first)."""
    spent = sum(float(r.get("cost_usd") or 0) for r in runs)
    done = sum(r.get("status") == "done" for r in runs)
    return {"spent": spent, "summaries": done, "courses": len(by_course(runs)),
            "average": spent / done if done else None}


def money(v: float) -> str:
    return f"${v:.4f}" if 0 < v < 0.01 else f"${v:.2f}"


def duration(seconds) -> str:
    s = int(seconds or 0)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d.%m.%Y, %H:%M" if hebrew() else "%d %b %Y, %H:%M")
    except ValueError:
        return iso


class BarChart(QWidget):
    """One horizontal bar per course, its cost written after it."""
    ROW = 30

    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[str, float]] = []
        theme.notifier.changed.connect(self.update)

    def set_items(self, items: list[tuple[str, float]]) -> None:
        self.items = items
        self.setFixedHeight(max(1, len(items)) * self.ROW + 4)
        self.update()

    def paintEvent(self, _) -> None:
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fm = p.fontMetrics()
        name_w = min(220, max(fm.horizontalAdvance(n) for n, _ in self.items) + 12)
        value_w = max(fm.horizontalAdvance(money(v)) for _, v in self.items) + 12
        span = max(1.0, self.width() - name_w - value_w)
        top = max(v for _, v in self.items) or 1.0
        for i, (name, value) in enumerate(self.items):
            y = i * self.ROW + 2
            p.setPen(QColor(theme.T["text"]))
            p.drawText(QRectF(0, y, name_w - 12, self.ROW - 6), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(name, Qt.ElideRight, name_w - 12))
            w = max(2.0, span * value / top)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.T["accent"]))
            p.drawRoundedRect(QRectF(name_w, y + 5, w, self.ROW - 16), 4, 4)
            p.setPen(QColor(theme.T["muted"]))
            p.drawText(QRectF(name_w + w + 8, y, value_w, self.ROW - 6), Qt.AlignVCenter | Qt.AlignLeft, money(value))


class RunRow(QWidget):
    """One run: date, model, status, how long, cost; a click shows its tokens and each chapter's cost."""

    def __init__(self, run: dict) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        status, tone = STATUS.get(run.get("status", ""), (t("Failed"), "danger"))
        self.head = button(CLOSED + "  " + when(run.get("date", "")), "link", self._toggle)
        self.head.setToolTip(t("Show the tokens and what each chapter cost"))
        self.status = label(status, tone=tone)
        lay.addLayout(row(self.head, label(MODELS.get(run.get("model", ""), run.get("model", "")), tone="muted"),
                          self.status, label(duration(run.get("duration_s")), tone="muted"), None,
                          label(money(float(run.get("cost_usd") or 0)), "big"), spacing=14))
        units = run.get("units") or {}
        lines = [t("Tokens: input {input:,} · output {output:,} · cache write {write:,} · cache read {read:,} · "
                   "{calls} API calls", input=run.get("input_tokens", 0), output=run.get("output_tokens", 0),
                   write=run.get("cache_write_tokens", 0), read=run.get("cache_read_tokens", 0),
                   calls=run.get("calls", 0))]
        lines += [f"{name}: {money(cost)}" for name, cost in sorted(units.items(), key=lambda kv: -kv[1])]
        self.details = label("\n".join(lines), "hint", wrap=True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.details.setContentsMargins(22, 0, 0, 4)
        self.details.hide()
        lay.addWidget(self.details)

    def _toggle(self) -> None:
        self.details.setVisible(not self.details.isVisible())
        text = self.head.text()
        self.head.setText(("▾" if self.details.isVisible() else CLOSED) + text[1:])


class CourseCard(Card):
    def __init__(self, course: CourseCost) -> None:
        super().__init__()
        name = label(course.name, "section")
        where = label(course.dir, "hint")
        where.setToolTip(course.dir)
        runs = len(course.runs)
        self.body.addLayout(row(name, None, label(money(course.total), "big")))
        self.body.addLayout(row(where, None, label(t("{n} run", n=runs) if runs == 1 else t("{n} runs", n=runs), tone="muted")))
        actions = []
        pdf = course.last_pdf
        if pdf and Path(pdf).exists():
            actions.append(button(t("Open last PDF"), on_click=lambda: open_path(pdf)))
        if course.dir and Path(course.dir).exists():
            actions.append(button(t("Show folder"), on_click=lambda: open_path(course.dir)))
        if pdf and Path(pdf).exists():
            actions.append(button(t("Show PDF in folder"), "link", lambda: reveal(pdf)))
        self.toggle = button(t("Show runs"), "link", self._toggle)
        self.body.addLayout(row(*actions, None, self.toggle))
        self.runs = QWidget()
        rl = QVBoxLayout(self.runs)
        rl.setContentsMargins(0, 4, 0, 0)
        rl.setSpacing(2)
        rl.addWidget(divider())
        for r in course.runs:
            rl.addWidget(RunRow(r))
        self.runs.hide()
        self.body.addWidget(self.runs)

    def _toggle(self) -> None:
        self.runs.setVisible(not self.runs.isVisible())
        self.toggle.setText(t("Hide runs") if self.runs.isVisible() else t("Show runs"))


class CostsPage(QWidget):
    name, title = "costs", t("Costs")
    subtitle = t("What your summaries cost, per course, worked out from the tokens each call used.")

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        tiles = QGridLayout()
        tiles.setSpacing(12)
        self.tiles: dict[str, object] = {}
        for i, (key, title) in enumerate((("spent", t("Spent")), ("summaries", t("Summaries")),
                                          ("courses", t("Courses")), ("average", t("Average per summary")))):
            card = Card()
            card.body.addWidget(label(title.upper(), "field"))
            value = label("", "h1")
            card.body.addWidget(value)
            self.tiles[key] = value
            tiles.addWidget(card, 0, i)
        lay.addLayout(tiles)

        self.chart_card = Card(t("Cost per course"))
        self.chart = BarChart()
        self.chart_card.body.addWidget(self.chart)
        lay.addWidget(self.chart_card)

        self.empty = Card()
        self.empty.body.addWidget(label(t("No runs yet. After your first summary, this shows what it cost."), tone="muted"))
        lay.addWidget(self.empty)

        self.courses = QWidget()
        self.courses_lay = QVBoxLayout(self.courses)
        self.courses_lay.setContentsMargins(0, 0, 0, 0)
        self.courses_lay.setSpacing(12)
        lay.addWidget(self.courses)

        note = label(t("These costs are an estimate: the tokens each call reported, at Anthropic's prices. "
                       'Your bill is in the <a href="{url}">Anthropic Console</a>.', url=CONSOLE_URL), "hint", wrap=True)
        note.setOpenExternalLinks(True)
        bottom = row(note, button(t("Refresh"), on_click=self.refresh))
        bottom.setStretch(0, 1)  # the note takes the width, so it wraps only when it must
        lay.addLayout(bottom)
        lay.addStretch(1)
        self.refresh()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.refresh()

    def refresh(self) -> None:
        runs = read_log(log_path())
        t = totals(runs)
        self.tiles["spent"].setText(money(t["spent"]))
        self.tiles["summaries"].setText(str(t["summaries"]))
        self.tiles["courses"].setText(str(t["courses"]))
        self.tiles["average"].setText(money(t["average"]) if t["average"] is not None else "—")
        courses = by_course(runs)
        self.chart.set_items([(c.name, c.total) for c in courses])
        self.chart_card.setVisible(bool(courses))
        self.empty.setVisible(not courses)
        while self.courses_lay.count():
            self.courses_lay.takeAt(0).widget().deleteLater()
        for c in courses:
            self.courses_lay.addWidget(CourseCard(c))

    def busy(self) -> bool:
        return False

    def shutdown(self) -> None:
        pass
