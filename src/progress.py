"""Turns main.py's printed lines into a progress estimate for the app's Summarize page."""
from __future__ import annotations

import math
import re
import time

SETUP, PDF = 0.03, 0.05  # bar shares before the first chapter and after the last
EXAM = 0.15  # share of a chapter's slice for its past-exam question
TAU = 25.0  # seconds; within a step the bar eases toward the step's end on this scale


class Progress:
    """Turns main.py's printed lines into a 0-1 estimate and a short label.

    Every chapter gets an equal slice of the bar. Chapters run in parallel and
    tag their lines "[<n>] ", so each keeps its own step. Inside a chapter,
    each part splits into reading+agenda, planning, the topic batches and the
    glossary, weighted roughly by how long those Claude calls take. Between
    lines a step eases toward its end, so the bar keeps moving but never
    overshoots; cached chapters jump straight to their end."""

    def __init__(self, with_tests: bool, unit: str = "Lecture") -> None:
        self.exam, self.unit = with_tests, unit
        self.units = 1
        self.chapters: dict[int, Chapter] = {}
        self.shown = 0.0
        self.span, self.t0 = (0.0, SETUP), time.monotonic()  # outside any chapter
        self.label = "Starting…"

    def _global(self, span: tuple[float, float], label: str) -> None:
        self.span, self.t0, self.label = span, time.monotonic(), label

    def feed(self, line: str) -> None:
        s = line.strip()
        if m := re.match(r"\[(\d+)\] (.*)", s):
            n = int(m[1])
            c = self.chapters.setdefault(n, Chapter())
            if label := c.feed(m[2].strip(), 1 - EXAM if self.exam else 1.0):
                self.label = f"{self.unit} {n} of {self.units}  ·  {label}"
        elif m := re.match(r"Course: .*units: (\d+)", s):
            self.units = max(1, int(m[1]))
        elif s.startswith("[course_context]"):
            self._global(self.span, "Reading the course")
        elif "no past-exam PDFs were found" in s:
            self.exam = False
        elif s.startswith("[pipeline] Uploading"):
            self._global(self.span, "Uploading past exams")
        elif s.startswith("Building the PDF"):
            self._global((1 - PDF, 1.0), "Building the PDF")

    def value(self) -> float:
        now = time.monotonic()
        if self.chapters and self.span[0] < 1 - PDF:
            size = (1 - SETUP - PDF) / self.units
            total = SETUP + size * sum(c.value(now) for c in self.chapters.values())
        else:
            total = _ease(self.span, self.t0, now)
        self.shown = max(self.shown, min(total, 1.0))
        return self.shown


def _ease(span: tuple[float, float], t0: float, now: float) -> float:
    lo, hi = span
    return lo + (hi - lo) * (1 - math.exp(-(now - t0) / TAU))


class Chapter:
    """One chapter's step, as a span of its own 0-1 slice."""

    def __init__(self) -> None:
        self.name, self.label, self.done = "", "Waiting", False  # its unit's name, its step, finished
        self.parts, self.part, self.first_topic = 1, 1, None
        self.span, self.t0 = (0.0, 0.0), time.monotonic()

    def _part(self, summary: float, lo: float, hi: float) -> tuple[float, float]:
        k = self.part - 1
        return summary * (k + lo) / self.parts, summary * (k + hi) / self.parts

    def feed(self, s: str, summary: float) -> str | None:
        """Moves to the step `s` starts and returns its label, or None."""
        span, label = None, None
        if m := re.match(r"\[pipeline\] (?:Processing|Using cached result for|Finished) unit '(.*)'$", s):
            self.name = m[1]
        if s.startswith("[pipeline] Finished unit"):  # its last line, past-exam page included
            span, label, self.done = (1.0, 1.0), "Done", True
        elif s.startswith("[pipeline] Using cached result for unit"):
            span, label = (summary, summary), "From cache"
        elif m := re.match(r"Part (\d+)/(\d+):", s):
            self.part, self.parts, self.first_topic = int(m[1]), int(m[2]), None
            if s.endswith("using cached result"):
                span, label = self._part(summary, 1, 1), "From cache"
            else:
                span, label = self._part(summary, 0, 0.15), "Reading the material"
        elif s.startswith("Planning content boundaries"):
            span, label = self._part(summary, 0.15, 0.25), "Planning topics"
        elif m := re.match(r"Writing topics (\d+)-(\d+)/(\d+)", s):
            a, b, last = map(int, m.groups())
            if self.first_topic is None:
                self.first_topic = a
            n = last - self.first_topic + 1
            lo, hi = (a - self.first_topic) / n, (b - self.first_topic + 1) / n
            span, label = self._part(summary, 0.25 + 0.65 * lo, 0.25 + 0.65 * hi), f"Writing topics {a}–{b}"
        elif s.startswith("Writing glossary"):
            span, label = self._part(summary, 0.9, 1), "Writing key terms"
        elif s.startswith("Looking for a past-exam question"):
            span, label = (summary, 1.0), "Finding an exam question"
        elif s.startswith(("Using cached exam question", "No past-exam question")):
            span = (1.0, 1.0)
        if span:
            self.span, self.t0 = span, time.monotonic()
        if label:
            self.label = label
        return label

    def value(self, now: float) -> float:
        return _ease(self.span, self.t0, now)

