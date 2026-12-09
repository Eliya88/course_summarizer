from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight, Rectangle
from pypdf.generic import ArrayObject, FloatObject

from src import keep_notes
from src.pdf_builder import IMAGE_SETTINGS, build_pdf


def _chapter(name: str, lines: int = 6) -> str:
    return f"## {name}\n\n" + "\n\n".join(f"Line {i} of {name}, worded so it appears only once." for i in range(lines))


def _build(path: Path, chapters: list) -> Path:
    sections = ["# Course\n\n" + "\n".join(f"@@TOC@@ {i}|{c}" for i, c in enumerate(chapters, 1))]
    sections += [_chapter(c) for c in chapters]
    return build_pdf(sections, path, chapter_titles=chapters)


def _highlight(pdf: Path, page: int, text: str) -> None:
    """Highlights the line holding `text`, the way a PDF reader saves one."""
    line = next(ln for ln in keep_notes._all_lines(pdf)[page] if text.replace(" ", "") in ln.key)
    writer = PdfWriter(clone_from=pdf)
    rect = (60, line.bottom, 540, line.top)
    note = Highlight(rect=rect, quad_points=ArrayObject(
        FloatObject(v) for v in (60, line.top, 540, line.top, 60, line.bottom, 540, line.bottom)))
    writer.add_annotation(page, note)
    writer.write(pdf)


def _text_under_notes(pdf: Path) -> list:
    doc, out = pdfium.PdfDocument(str(pdf)), []
    for p, page in enumerate(PdfReader(pdf).pages):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if a["/Subtype"] == "/Highlight":
                x0, y0, x1, y1 = (float(v) for v in a["/Rect"])
                out.append((p, doc[p].get_textpage().get_text_bounded(x0, y0 + 2, x1, y1 - 2).strip()))
    return out


def test_a_highlight_follows_its_line_when_a_lecture_is_added_before_it(tmp_path):
    old = _build(tmp_path / "old.pdf", ["Alpha", "Beta"])
    _highlight(old, 2, "Line 3 of Beta")
    assert keep_notes.count_notes(old) == 1  # the cover's chapter links aren't notes

    new = _build(tmp_path / "new.pdf", ["Alpha", "Inserted", "Beta"])
    result = keep_notes.carry_notes(old, new)

    assert (result.kept, result.lost_pages) == (1, [])
    [(page, text)] = _text_under_notes(new)
    assert page == 3 and "Line 3 of Beta, worded so it appears only once" in text


def test_a_highlight_on_reworded_text_is_reported_not_misplaced(tmp_path):
    old = _build(tmp_path / "old.pdf", ["Alpha", "Beta"])
    _highlight(old, 2, "Line 3 of Beta")

    new = _build(tmp_path / "new.pdf", ["Alpha", "Gamma"])
    result = keep_notes.carry_notes(old, new)

    assert (result.kept, result.lost_pages) == (0, [3])
    assert keep_notes.count_notes(new) == 0


def test_carrying_the_same_note_twice_adds_it_once(tmp_path):
    """Combine carries from the full PDF and the part PDFs; a note in both lands once."""
    old = _build(tmp_path / "old.pdf", ["Alpha", "Beta"])
    _highlight(old, 2, "Line 3 of Beta")
    part = tmp_path / "part.pdf"
    part.write_bytes(old.read_bytes())
    new = _build(tmp_path / "new.pdf", ["Alpha", "Beta"])
    keep_notes.carry_notes(old, new)
    assert keep_notes.carry_notes(part, new).kept == 1
    assert keep_notes.count_notes(new) == 1


def test_carrying_several_old_pdfs_at_once_is_the_same_as_one_by_one(tmp_path):
    full = _build(tmp_path / "full.pdf", ["Alpha", "Beta"])
    _highlight(full, 2, "Line 3 of Beta")
    part = _build(tmp_path / "part.pdf", ["Alpha", "Gamma"])
    _highlight(part, 1, "Line 1 of Alpha")
    _highlight(part, 2, "Line 4 of Gamma")  # Gamma is gone: lost either way
    one_by_one = _build(tmp_path / "one.pdf", ["Alpha", "Inserted", "Beta"])
    at_once = tmp_path / "at_once.pdf"
    at_once.write_bytes(one_by_one.read_bytes())

    expected = [keep_notes.carry_notes(full, one_by_one), keep_notes.carry_notes(part, one_by_one)]
    results = keep_notes.carry_notes_many([full, tmp_path / "missing.pdf", part], at_once)

    assert results[1].error is not None  # a copy that can't be read doesn't stop the others
    assert [(r.kept, r.lost_pages) for r in (results[0], results[2])] == [(r.kept, r.lost_pages) for r in expected]
    assert _text_under_notes(at_once) == _text_under_notes(one_by_one)


def test_only_pages_that_can_hold_a_wanted_line_are_read(tmp_path):
    pdf = _build(tmp_path / "x.pdf", ["Alpha", "Beta", "Gamma"])
    every = keep_notes._all_lines(pdf)
    wanted = {every[2][3].key}
    some = keep_notes._lines_of(pdf, wanted=wanted)
    assert some[2] == every[2]
    assert all(some[p] == [] for p in some if p != 2)  # no other page has that line


def test_a_note_on_a_figure_survives_a_different_compression(tmp_path, monkeypatch):
    figure = tmp_path / "figure.png"
    Image.linear_gradient("L").resize((300, 200)).convert("RGB").save(figure)
    md = f"## Figures\n\nThe text before the figure, worded so it appears only once.\n@@IMG@@ {figure}\nAfter it."

    monkeypatch.setattr(IMAGE_SETTINGS, "compression_level", 9)
    old = build_pdf(["# Course", md], tmp_path / "old.pdf", chapter_titles=["Figures"])
    line = next(ln for ln in keep_notes._all_lines(old)[1] if ln.key.startswith("image:"))
    writer = PdfWriter(clone_from=old)
    writer.add_annotation(1, Rectangle(rect=(250, line.bottom + 10, 300, line.top - 10)))  # drawn on the figure
    writer.write(old)

    monkeypatch.setattr(IMAGE_SETTINGS, "compression_level", 1)
    new = build_pdf(["# Course", md], tmp_path / "new.pdf", chapter_titles=["Figures"])
    stored = [{x.get_object()._data for x in PdfReader(p).pages[1]["/Resources"]["/XObject"].values()}
              for p in (old, new)]
    assert stored[0] != stored[1]  # the figure is stored differently

    assert keep_notes.carry_notes(old, new).kept == 1
