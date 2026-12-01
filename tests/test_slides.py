"""PowerPoint lectures: picked up next to PDFs, converted once, reused until the deck changes."""
import os

import pytest

from src import config, slides
from src.config import discover_course_config, slide_files


def test_slide_files_prefers_pdf_and_skips_lock_files(tmp_path):
    for name in ("L1.pdf", "L1.pptx", "L2.pptx", "L2.ppt", "L10.ppt", "~$L2.pptx", "_old.pptx", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in slide_files(tmp_path)] == ["L1.pdf", "L2.pptx", "L10.ppt"]


@pytest.fixture(autouse=True)
def windows_converters(monkeypatch):
    """The tests below cover the Windows chain; never drive the real PowerPoint/Keynote on a Mac."""
    monkeypatch.setattr(slides, "MAC", False)


def test_mac_tries_powerpoint_then_keynote_then_libreoffice(tmp_path, monkeypatch):
    tried = []

    def fail(name):
        def convert(deck, pdf):
            tried.append(name)
            raise RuntimeError(f"{name} isn't installed")
        return convert

    monkeypatch.setattr(slides, "MAC", True)
    monkeypatch.setattr(slides, "_mac_powerpoint", fail("powerpoint"))
    monkeypatch.setattr(slides, "_keynote", lambda deck, pdf: (tried.append("keynote"), pdf.write_bytes(b"%PDF")))
    monkeypatch.setattr(slides, "_libreoffice", fail("libreoffice"))
    deck = tmp_path / "L1.pptx"
    deck.write_bytes(b"x")
    assert slides.to_pdf(deck, tmp_path / "out").read_bytes() == b"%PDF"
    assert tried == ["powerpoint", "keynote"]


@pytest.fixture
def fake_converter(monkeypatch):
    made = []

    def convert(deck, pdf):
        made.append(deck.name)
        pdf.write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(slides, "_powerpoint", convert)
    return made


def test_to_pdf_converts_once_and_reuses(tmp_path, fake_converter):
    deck = tmp_path / "L1.pptx"
    deck.write_bytes(b"x")
    out = tmp_path / "out"
    pdf = slides.to_pdf(deck, out)
    assert pdf == out / "L1.pdf" and pdf.exists()
    assert slides.to_pdf(deck, out) == pdf
    assert fake_converter == ["L1.pptx"]

    later = pdf.stat().st_mtime + 10  # the deck was edited: convert again
    os.utime(deck, (later, later))
    slides.to_pdf(deck, out)
    assert fake_converter == ["L1.pptx", "L1.pptx"]


def test_to_pdf_falls_back_to_libreoffice(tmp_path, monkeypatch):
    def fail(deck, pdf):
        raise RuntimeError("no PowerPoint")

    monkeypatch.setattr(slides, "_powerpoint", fail)
    monkeypatch.setattr(slides, "_libreoffice", lambda deck, pdf: pdf.write_bytes(b"%PDF"))
    deck = tmp_path / "L1.pptx"
    deck.write_bytes(b"x")
    assert slides.to_pdf(deck, tmp_path / "out").exists()


def test_to_pdf_with_no_converter_says_what_to_do(tmp_path, monkeypatch):
    def fail(deck, pdf):
        raise RuntimeError("missing")

    monkeypatch.setattr(slides, "_powerpoint", fail)
    monkeypatch.setattr(slides, "_libreoffice", fail)
    deck = tmp_path / "L1.pptx"
    deck.write_bytes(b"x")
    with pytest.raises(RuntimeError, match="install PowerPoint, Keynote \(Mac\) or LibreOffice"):
        slides.to_pdf(deck, tmp_path / "out")
    assert not list((tmp_path / "out").glob("*.pdf"))


def test_course_with_a_deck(tmp_path, monkeypatch, fake_converter):
    lectures = tmp_path / "NLP" / "Lectures"
    lectures.mkdir(parents=True)
    (lectures / "L1 - Intro.pdf").write_bytes(b"%PDF")
    (lectures / "L2 - Parsing.pptx").write_bytes(b"x")
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path / "data")
    course = discover_course_config(tmp_path / "NLP")
    assert [u.name for u in course.units] == ["L1 - Intro", "L2 - Parsing"]
    deck_pdf = course.lectures_dir / course.units[1].lecture_files[0]
    assert deck_pdf.exists() and deck_pdf.suffix == ".pdf" and "cache" in deck_pdf.parts
    assert config.lecture_numbers(course.units) == [1, 2]
