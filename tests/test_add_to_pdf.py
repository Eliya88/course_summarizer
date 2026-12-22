"""Adding new chapters to a summary PDF made earlier (src/add_to_pdf.py)."""
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight
from pypdf.generic import ArrayObject, FloatObject

import main
from src.add_to_pdf import add_chapters, find_layout, read_summary, title_key
from src.pdf_builder import build_pdf


def _chapter(name: str, sentences: int = 60) -> str:
    return f"# {name}\n## נושאים:\n\n1. נושא\n### 1. נושא\n" + "משפט לבדיקה של הסיכום. " * sentences


def _summary(path: Path, names: list[str]) -> Path:
    cover = "# קורס\n## סיכום קורס\n\n## תוכן עניינים\n\n" + "\n".join(
        f"@@TOC@@ {i}|{n}" for i, n in enumerate(names, start=1))
    return build_pdf([cover, *(_chapter(n) for n in names)], path, course_name="קורס", chapter_titles=names)


def _targets(reader: PdfReader, page: int) -> list[int]:
    index = {p.indirect_reference.idnum: i for i, p in enumerate(reader.pages)}
    return [index[a.get_object()["/Dest"][0].idnum] for a in reader.pages[page].get("/Annots") or []
            if a.get_object().get("/Subtype") == "/Link"]


def _highlight(path: Path, page: int) -> None:
    writer = PdfWriter(clone_from=str(path))
    writer.add_annotation(page, Highlight(rect=(100, 400, 300, 420), quad_points=ArrayObject(
        [FloatObject(x) for x in (100, 420, 300, 420, 100, 400, 300, 400)])))
    with open(path, "wb") as f:
        writer.write(f)


def test_new_chapters_go_before_the_back_cover_and_into_the_contents(tmp_path):
    pdf = _summary(tmp_path / "s.pdf", ["L1 - One", "L2 - Two"])
    _highlight(pdf, 2)
    before = read_summary(pdf)
    assert (before.cover_pages, before.chapters) == (1, 2)
    old_starts = sorted(set(_targets(PdfReader(str(pdf)), 0)))
    old_back = PdfReader(str(pdf)).pages[-1].extract_text()

    add_chapters(pdf, [_chapter("L3 - Three"), _chapter("L4 - Four")], ["L3 - Three", "L4 - Four"], "קורס", tmp_path / "work")

    after = read_summary(pdf)
    assert (after.cover_pages, after.chapters) == (1, 4)
    reader = PdfReader(str(pdf))
    starts = sorted(set(_targets(reader, 0)))
    assert starts[:2] == old_starts  # the old entries still go to the old chapters
    assert starts[2] == before.pages - 1  # the first new chapter starts where the back cover was
    assert len(reader.pages) > before.pages
    assert old_back.split()[0] in reader.pages[-1].extract_text()  # the back cover stays last
    notes = [a.get_object()["/Subtype"] for a in reader.pages[2].get("/Annots") or []]
    assert "/Highlight" in notes  # the old page, with its note, is untouched
    for page in range(len(reader.pages)):  # every link points at a page of this PDF
        _targets(reader, page)


def test_a_full_contents_page_continues_on_a_new_cover_page(tmp_path):
    names = [f"L{i} - A long lecture title that takes room on the cover {i}" for i in range(1, 19)]
    pdf = _summary(tmp_path / "s.pdf", names)
    before = read_summary(pdf)
    add_chapters(pdf, [_chapter("L19 - X"), _chapter("L20 - Y")], ["L19 - X", "L20 - Y"], "קורס", tmp_path / "w")
    after = read_summary(pdf)
    assert after.chapters == 20
    assert after.cover_pages == before.cover_pages + 1
    assert len(PdfReader(str(pdf)).pages) > before.pages + 1


def test_a_pdf_not_made_by_the_app_is_refused(tmp_path):
    other = tmp_path / "other.pdf"
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(595, 842)
    with open(other, "wb") as f:
        writer.write(f)
    with pytest.raises(ValueError, match="doesn't look like a summary"):
        read_summary(other)


def _without_links(src: Path, dst: Path) -> Path:
    """What an app like GoodNotes exports: the same pages, no links."""
    writer = PdfWriter(clone_from=str(src))
    for page in writer.pages:
        if "/Annots" in page:
            del page["/Annots"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        writer.write(f)
    return dst


def test_a_pdf_that_lost_its_links_is_read_through_the_summary_it_came_from(tmp_path):
    original = _summary(tmp_path / "course" / "s.pdf", ["L1 - One", "L2 - Two"])
    exported = _without_links(original, tmp_path / "course" / "notes" / "s 3.pdf")
    assert find_layout(exported)[1] is None  # the original isn't next to it, and subfolders aren't searched

    layout, found = find_layout(exported, course_folder=tmp_path / "course")
    assert found == original and layout.chapters == 2
    add_chapters(exported, [_chapter("L3 - Three")], ["L3 - Three"], "קורס", tmp_path / "w",
                 summary=layout, original=found)
    after = read_summary(exported)  # it has its links again, with the new one
    assert after.chapters == 3
    reader = PdfReader(str(exported))
    assert len(set(_targets(reader, 0))) == 3
    assert layout.titles == (title_key("L1 - One"), title_key("L2 - Two"))  # read from the original


def test_only_the_course_folder_is_searched_with_its_subfolders(tmp_path):
    original = _summary(tmp_path / "Downloads" / "old" / "s.pdf", ["L1 - One", "L2 - Two"])
    exported = _without_links(original, tmp_path / "Downloads" / "s 3.pdf")
    layout, found = find_layout(exported, near=[tmp_path / "Downloads"])
    assert found is None and layout.from_pages  # not found in Downloads/old: read from its own pages


def test_without_the_original_the_layout_is_read_from_the_pages(tmp_path):
    names = ["L1 - One", "L2 - A long lecture title that wraps onto a second line of the table of contents "
             "on the cover page", "L3 - Three"]
    original = _summary(tmp_path / "s.pdf", names)
    exported = _without_links(original, tmp_path / "notes" / "s 4.pdf")
    real = read_summary(original)
    layout, found = find_layout(exported)
    assert found is None and layout.from_pages
    assert (layout.pages, layout.cover_pages, layout.chapters) == (real.pages, real.cover_pages, 3)
    assert abs(layout.toc_bottom - real.toc_bottom) < 2
    assert layout.titles == real.titles
    assert sorted({start for _, _, start in layout.restore}) == sorted(set(_targets(PdfReader(str(original)), 0)))

    _highlight(exported, 2)
    add_chapters(exported, [_chapter("L4 - Four")], ["L4 - Four"], "קורס", tmp_path / "w", summary=layout)
    after = read_summary(exported)  # clickable again: the old entries and the new one
    assert after.chapters == 4 and after.cover_pages == 1
    reader = PdfReader(str(exported))
    assert len(set(_targets(reader, 0))) == 4
    assert "/Highlight" in [a.get_object()["/Subtype"] for a in reader.pages[2].get("/Annots") or []]


def test_a_full_cover_is_read_from_the_pages_too(tmp_path):
    names = [f"L{i} - A long lecture title that takes room on the cover {i}" for i in range(1, 19)]
    original = _summary(tmp_path / "s.pdf", names)
    real = read_summary(original)
    layout, _ = find_layout(_without_links(original, tmp_path / "n" / "s.pdf"))
    assert (layout.cover_pages, layout.chapters) == (real.cover_pages, 18)
    assert abs(layout.toc_bottom - real.toc_bottom) < 2


def _report(path: Path, color=(0, 0, 0), pages: int = 6) -> Path:
    """An ordinary PDF, not a summary: a 24pt heading at the top of each page and 12pt text."""
    from fpdf import FPDF
    pdf = FPDF(format="A4", unit="pt")
    pdf.set_font("helvetica")
    for i in range(pages):
        pdf.add_page()
        pdf.set_text_color(*color)
        pdf.set_xy(60, 75)
        pdf.set_font_size(24)
        pdf.cell(0, 30, f"Section {i}")
        pdf.set_font_size(12)
        for k in range(8):
            pdf.set_xy(60, 140 + 30 * k)
            pdf.cell(0, 14, f"Line {k} of an ordinary report.")
    pdf.output(str(path))
    return path


@pytest.mark.parametrize("color", [(0, 0, 0), (172, 74, 39)])
def test_a_pdf_not_made_by_the_app_is_refused_when_read_from_its_pages(tmp_path, color):
    report = _report(tmp_path / "report.pdf", color)
    with pytest.raises(ValueError, match="doesn't look like a summary"):
        find_layout(report)


def test_a_note_typed_on_the_cover_is_not_read_as_an_entry(tmp_path):
    from fpdf import FPDF
    original = _summary(tmp_path / "s.pdf", ["L1 - One", "L2 - Two", "L3 - Three"])
    note = FPDF(format="A4", unit="pt")
    note.add_page()
    note.set_font("helvetica", size=12)
    note.set_xy(80, 700)
    note.cell(0, 14, "Remember: the exam covers L1-L3")
    note.output(str(tmp_path / "note.pdf"))
    exported = _without_links(original, tmp_path / "notes" / "s.pdf")
    writer = PdfWriter(clone_from=str(exported))
    writer.pages[0].merge_page(PdfReader(str(tmp_path / "note.pdf")).pages[0])
    with open(exported, "wb") as f:
        writer.write(f)

    layout, _ = find_layout(exported)
    assert layout.chapters == 3 and len({start for _, _, start in layout.restore}) == 3
    add_chapters(exported, [_chapter("L4 - Four")], ["L4 - Four"], "קורס", tmp_path / "w", summary=layout)
    after = read_summary(exported)  # numbered 4, and every entry links, so it can be added to again
    assert after.chapters == 4 and len(set(_targets(PdfReader(str(exported)), 0))) == 4


def test_an_apostrophe_in_an_entry_doesnt_split_its_line(tmp_path):
    names = ["L1 - Bayes' rule", "L2 - The students' guide to Codd's rules", "L3 - Three", "L4 - Peterson's lock"]
    original = _summary(tmp_path / "s.pdf", names)
    layout, _ = find_layout(_without_links(original, tmp_path / "n" / "s.pdf"))
    assert layout.chapters == 4
    assert sorted({start for _, _, start in layout.restore}) == sorted(set(_targets(PdfReader(str(original)), 0)))


def test_a_24pt_line_above_where_titles_sit_doesnt_start_a_chapter(tmp_path):
    from fpdf import FPDF
    from src.pdf_builder import HEADING_COLOR
    original = _summary(tmp_path / "s.pdf", ["L1 - One", "L2 - Two"])
    # A code line drawn as a 24pt heading at the top of a page inside chapter 1, wrapping onto a second line
    # that is as high as a chapter title.
    page = next(i for i in range(2, len(PdfReader(str(original)).pages)) if i not in _targets(PdfReader(str(original)), 0))
    heading = FPDF(format="A4", unit="pt")
    heading.add_page()
    heading.set_font("helvetica", size=24)
    heading.set_text_color(*HEADING_COLOR)
    for k, top in enumerate((76, 102)):
        heading.set_xy(60, top)
        heading.cell(0, 26, f"# a code line, part {k}")
    heading.output(str(tmp_path / "h.pdf"))
    exported = _without_links(original, tmp_path / "n" / "s.pdf")
    writer = PdfWriter(clone_from=str(exported))
    writer.pages[page].merge_page(PdfReader(str(tmp_path / "h.pdf")).pages[0])
    with open(exported, "wb") as f:
        writer.write(f)
    layout, _ = find_layout(exported)
    assert layout.chapters == 2 and page not in {start for _, _, start in layout.restore}


def test_the_entries_titles_are_read_long_and_short(tmp_path):
    names = ["L1 - Intro", "L2 - A long lecture title that wraps onto a second line of the table of contents "
             "on the cover page", "L3 - Indexing I"]
    pdf = _summary(tmp_path / "s.pdf", names)
    assert read_summary(pdf).titles == tuple(title_key(n) for n in names)


def test_adding_needs_a_range(tmp_path, capsys):
    pdf = _summary(tmp_path / "s.pdf", ["L1 - One", "L2 - Two"])
    with pytest.raises(SystemExit):
        main.main(["--course-dir", str(tmp_path), "--add-to", str(pdf)])
    assert "--add-to needs the lectures" in capsys.readouterr().err


def test_lectures_already_in_the_pdf_are_refused_before_any_claude_call(tmp_path, monkeypatch):
    course = tmp_path / "Course"
    (course / "Lectures").mkdir(parents=True)
    for name in ("L1 - One", "L2 - Two", "L3 - Three"):
        _without_links(_summary(tmp_path / "x.pdf", ["x"]), course / "Lectures" / f"{name}.pdf")
    pdf = _summary(tmp_path / "s.pdf", ["L1 - One", "L2 - Two"])
    monkeypatch.setattr(main, "run", lambda *a, **k: pytest.fail("Claude was called"))
    with pytest.raises(SystemExit, match="Already in s.pdf: L2 - Two"):
        main.main(["--course-dir", str(course), "--lectures", "2-3", "--add-to", str(pdf)])
