"""What a course folder holds, for the app to show before a run: its lectures (with their numbers, whether a
transcript joins them and whether they're summarized already), exercises, transcripts and past exams.

It finds them the way main.py does (src/config.py), but never converts a PowerPoint deck: a deck that hasn't
been turned into a PDF yet simply isn't summarized yet. Nothing here calls Claude.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .config import (DEFAULT_MODEL, _EXAM_DIR_NAMES, _EXERCISE_DIR_NAMES, _LECTURE_DIR_NAMES, CourseConfig, Unit,
                     _clean_unit_name, _find_subdir, attach_transcripts, lecture_numbers, slide_files)
from .paths import data_dir


@dataclass
class Chapter:
    name: str  # the unit's name, as main.py's "[pipeline] ... unit '<name>'" lines give it
    file: str  # the lecture's file name ("" for a transcript with no slides)
    number: Optional[int]  # its lecture number (--lectures); None for an exercise with no number
    exercise: bool = False
    transcript: bool = False  # a transcript joins it
    cached: bool = False  # summarized already with this model: free to put in a PDF again


@dataclass
class CourseScan:
    folder: Path
    lectures: List[Chapter] = field(default_factory=list)  # lecture units, transcript-only ones included
    exercises: List[Chapter] = field(default_factory=list)
    decks: int = 0  # PowerPoint lectures
    transcripts: int = 0
    exams: int = 0

    @property
    def last(self) -> int:
        """The highest lecture number ("3-" runs to it)."""
        return max((c.number for c in self.lectures if c.number), default=0)

    @property
    def numbers(self) -> List[int]:
        return [c.number for c in self.lectures if c.number]

    def summary(self) -> str:
        """"12 lectures (3 PowerPoint) · 4 exercises · 10 transcripts · 5 past exams · 7 of 12 summarized already"."""
        def n(count: int, word: str) -> str:
            return f"{count} {word}{'' if count == 1 else 's'}"
        parts = [n(len(self.lectures), "lecture") + (f" ({self.decks} PowerPoint)" if self.decks else "")]
        parts += [n(len(self.exercises), "exercise")] if self.exercises else []
        parts += [n(self.transcripts, "transcript")] if self.transcripts else []
        parts += [n(self.exams, "past exam")] if self.exams else []
        done = sum(c.cached for c in self.lectures)
        if self.lectures:
            parts.append(f"{done} of {len(self.lectures)} summarized already (free)" if done else
                         "none summarized yet")
        return "  ·  ".join(parts)


def scan_course(folder: Path, model: str = DEFAULT_MODEL, instructions: str = "") -> CourseScan:
    """Reads the course folder like discover_course_config + attach_transcripts. `model` and `instructions`
    are part of each summary's cache key, so they decide what counts as summarized already."""
    from .pipeline import is_cached  # imports the Claude client; only needed here

    course_dir = Path(folder).resolve()
    scan = CourseScan(course_dir)
    if not course_dir.is_dir():
        return scan
    lectures_dir = _find_subdir(course_dir, _LECTURE_DIR_NAMES) or course_dir / "Lectures"
    exercises_dir = _find_subdir(course_dir, _EXERCISE_DIR_NAMES) or course_dir / "Exercises"
    output_dir = data_dir() / course_dir.name
    stale: set = set()  # decks whose PDF isn't made yet, or is older than the deck

    def unit_files(d: Path, kind: str) -> List[str]:
        out = []
        for p in slide_files(d):
            if p.suffix.lower() == ".pdf":
                out.append(p.name)
                continue
            pdf = output_dir / "cache" / "slides" / kind / (p.stem + ".pdf")  # where src/slides.py puts it
            if not pdf.exists() or pdf.stat().st_mtime < p.stat().st_mtime:
                stale.add(str(pdf))
            out.append(str(pdf))
            scan.decks += kind == "lectures"
        return out

    units = [Unit(name=_clean_unit_name(Path(f).stem), lecture_files=[f]) for f in unit_files(lectures_dir, "lectures")]
    units += [Unit(name=f"{_clean_unit_name(Path(f).stem)} (Exercise)", exercise_files=[f])
              for f in unit_files(exercises_dir, "exercises")]
    course = CourseConfig(course_name=course_dir.name, root_dir=course_dir, lectures_dir=lectures_dir,
                          exercises_dir=exercises_dir, output_dir=output_dir, units=units, model=model,
                          exams_dir=_find_subdir(course_dir, _EXAM_DIR_NAMES), instructions=instructions.strip())
    # It prints a line for a transcript that matches no lecture, which the app doesn't show. (Not
    # redirect_stdout: that swaps sys.stdout for every thread, and the app scans in the background.)
    scan.transcripts = attach_transcripts(course)
    scan.exams = len(course.exam_paths())

    for unit, number in zip(course.units, lecture_numbers(course.units)):
        files = unit.lecture_files or unit.exercise_files
        chapter = Chapter(unit.name, Path(files[0]).name if files else "", number,
                          exercise=not (unit.lecture_files or unit.transcript_files),
                          transcript=bool(unit.transcript_files),
                          cached=not any(f in stale for f in files) and is_cached(course, unit))
        (scan.exercises if chapter.exercise else scan.lectures).append(chapter)
    return scan
