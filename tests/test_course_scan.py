import os
import time

from src import pipeline
from src.config import attach_transcripts, discover_course_config
from src.course_scan import scan_course


def _course(tmp_path):
    course = tmp_path / "courses" / "NLP"
    for rel in ("Lectures/L1 - Intro.pdf", "Lectures/L2.pdf", "Lectures/Lecture 3.pptx", "Exercises/Ex1.pdf",
                "Recordings/Transcripts/L2.txt", "Recordings/Transcripts/L4.txt", "Exams/2024.pdf"):
        (course / rel).parent.mkdir(parents=True, exist_ok=True)
        (course / rel).write_text("x", encoding="utf-8")
    return course


def test_scan_finds_what_main_py_would_use(tmp_path, monkeypatch):
    monkeypatch.setenv("COURSE_SUMMARIZER_DATA", str(tmp_path / "data"))
    scan = scan_course(_course(tmp_path))
    assert [(c.name, c.number, c.transcript) for c in scan.lectures] == [
        # L4: a transcript with no slides. In main.py's order (attach_transcripts sorts by name).
        ("L1 - Intro", 1, False), ("L2", 2, True), ("L4", 4, True), ("Lecture 3", 3, False)]
    assert [c.name for c in scan.exercises] == ["Ex1 (Exercise)"]
    assert (scan.decks, scan.transcripts, scan.exams, scan.last) == (1, 2, 1, 4)
    assert not any(c.cached for c in scan.lectures)
    assert scan.summary() == ("4 lectures (1 PowerPoint)  ·  1 exercise  ·  2 transcripts  ·  1 past exam  ·  "
                              "none summarized yet")
    assert not (tmp_path / "data" / "NLP" / "cache" / "slides").exists()  # the deck wasn't converted


def test_summarized_lectures_count_as_free_for_their_model_only(tmp_path, monkeypatch):
    monkeypatch.setenv("COURSE_SUMMARIZER_DATA", str(tmp_path / "data"))
    folder = _course(tmp_path)
    # The deck's PDF, made earlier (src/slides.py keeps it here), and newer than the deck.
    deck_pdf = tmp_path / "data" / "NLP" / "cache" / "slides" / "lectures" / "Lecture 3.pdf"
    deck_pdf.parent.mkdir(parents=True)
    deck_pdf.write_text("pdf", encoding="utf-8")
    later = time.time() + 5
    os.utime(deck_pdf, (later, later))
    # Summaries main.py saved for L1 and the deck, with the default model.
    course = discover_course_config(folder)
    attach_transcripts(course)
    for unit in course.units:
        if unit.name in ("L1 - Intro", "Lecture 3"):
            path = pipeline._unit_cache_path(course, unit)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"markdown": ""}', encoding="utf-8")

    scan = scan_course(folder)
    assert [c.name for c in scan.lectures if c.cached] == ["L1 - Intro", "Lecture 3"]
    assert scan.summary().endswith("2 of 4 summarized already (free)")
    assert not any(c.cached for c in scan_course(folder, model="claude-opus-5-5").lectures)
    assert not any(c.cached for c in scan_course(folder, instructions="Use footnotes").lectures)

    # A deck edited after its PDF was made is made again, so it isn't free any more.
    os.utime(folder / "Lectures" / "Lecture 3.pptx", (later + 10, later + 10))
    assert [c.name for c in scan_course(folder).lectures if c.cached] == ["L1 - Intro"]
