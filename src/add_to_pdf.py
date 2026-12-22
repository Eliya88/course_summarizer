"""Adds newly summarized chapters (or lectures) to a summary PDF this app made earlier, on this computer
or on someone else's.

The PDF's own pages stay exactly as they are, so the highlights and notes made on them stay put. The new
chapters go in before the back cover, their entries are added under the cover's table of contents (clickable,
numbered on from the last one), and the page numbers carry on from the PDF's. If the longer table of contents
needs another cover page, the pages after it get their printed numbers redrawn one higher (and so
does the back cover, always).

Everything is read from the PDF itself: the cover's table of contents links say how many chapters it has and
where the cover ends, and the last page is the back cover. A PDF that lost its links (exported from GoodNotes,
say, which also burns the notes into the pages) is read through the summary it came from, if it's around (a
PDF the app made with the same number of pages, near it or in the course folder), and otherwise from its pages
themselves: the cover's entries by their size and spacing, and each chapter's start by its title (find_layout).
"""
from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import Fit, NameObject

from . import pdf_builder
from .pdf_builder import NotebookPDF, PAGE_MARGIN, build_pdf

_PT_TO_MM = 25.4 / 72
_URI_PREFIX = "toc:"  # the cover overlay's links, matched back to their chapter (see _toc_overlay)


@dataclass
class Summary:
    """What add_chapters needs to know about the PDF it adds to (pages counted from 0)."""
    pages: int
    cover_pages: int  # the pages before the first chapter: the cover and its table of contents
    chapters: int  # entries in the table of contents
    toc_bottom: float  # bottom of the last entry on the last cover page, in points from the page's bottom
    titles: Tuple[str, ...] = ()  # the entries' titles as title_key gives them ("" where unreadable)
    # Read from the pages, not the links: the table of contents links to put back, (page, rect, target)
    # each; empty when the chapters' first pages couldn't all be told apart.
    restore: Tuple[Tuple[int, List[float], int], ...] = ()
    from_pages: bool = False


def title_key(title: str) -> str:
    """A title reduced to its letters and digits, lowercased: to compare a unit's name with an entry."""
    return "".join(c for c in title.lower() if c.isalnum())


def _entry_titles(path: Path, cover: List[List[Tuple[List[float], int, list]]], starts: List[int]) -> Tuple[str, ...]:
    """The contents entries' titles, read from under their links (an entry can take several lines, each its
    own link), without the entry's number. Best effort: an entry whose text doesn't come out right (Hebrew
    may come out reversed, and a PDF another app rewrote may come out garbled) just won't match a name."""
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(path))
        text: Dict[int, List[str]] = {d: [] for d in starts}
        for i, links in enumerate(cover):
            page_text = doc[i].get_textpage()
            for rect, d, _ in links:
                text[d].append(page_text.get_text_bounded(*rect))
        doc.close()
    except Exception:
        return ()
    titles = []
    for k, d in enumerate(starts, start=1):
        # The number is ".3" at the end of the entry's first line (the cover is right to left), or "3." first.
        lines = [re.sub(rf"^\s*{k}\.\s*|\s*\.{k}\s*$", "", line, count=1) for line in text[d]]
        titles.append(title_key("".join(lines)))
    return tuple(titles)


def _dest(annot, page_index: Dict[int, int]) -> Optional[Tuple[int, list]]:
    """(target page index, the /XYZ arguments) of an internal link annotation, else None."""
    dest = annot.get("/Dest")
    if dest is None and (action := annot.get("/A")) is not None:
        dest = action.get_object().get("/D")
    if dest is None:
        return None
    dest = dest.get_object()
    if not isinstance(dest, list) or not dest or not hasattr(dest[0], "idnum"):
        return None
    target = page_index.get(dest[0].idnum)
    return None if target is None else (target, list(dest[1:]))


def _links(page, page_index: Dict[int, int]) -> List[Tuple[list, int, list]]:
    """(rect, target page index, /XYZ arguments) of each internal link on `page`."""
    out = []
    for ref in page.get("/Annots") or []:
        annot = ref.get_object()
        if annot.get("/Subtype") == "/Link" and (d := _dest(annot, page_index)) is not None:
            out.append(([float(x) for x in annot["/Rect"]], *d))
    return out


def read_summary(path: Path) -> Summary:
    """Reads the layout of a summary PDF made by this app. ValueError if it isn't one."""
    not_ours = (f"{path.name} doesn't look like a summary made by Course Summarizer "
                "(no clickable table of contents on its first page).")
    try:
        reader = PdfReader(str(path))
        pages = reader.pages
    except Exception as e:
        raise ValueError(f"Couldn't read {path.name}: {e}") from e
    page_index = {p.indirect_reference.idnum: i for i, p in enumerate(pages)}
    first = [d for _, d, _ in _links(pages[0], page_index)] if len(pages) >= 3 else []
    if not first:
        raise NoLinks(not_ours)
    cover_pages = min(first)
    if cover_pages < 1:
        raise ValueError(not_ours)
    starts, bottom, cover = set(), None, []
    for i in range(cover_pages):
        links = _links(pages[i], page_index)
        cover.append(links)
        starts |= {d for _, d, _ in links}
        if i == cover_pages - 1 and links:
            bottom = min(rect[1] for rect, _, _ in links)
    if bottom is None or max(starts) >= len(pages) - 1:
        raise ValueError(not_ours)
    return Summary(pages=len(pages), cover_pages=cover_pages, chapters=len(starts), toc_bottom=bottom,
                   titles=_entry_titles(path, cover, sorted(starts)))


class NoLinks(ValueError):
    """The PDF has no table of contents links (maybe a summary that lost them on export)."""


# What pdf_builder draws, in points: the cover's entries are 12pt lines whose (link) box is 20.4 high and
# centered on the line; an entry's wrapped lines are ~20 apart, entries ~28. A chapter's first page has its
# 24pt title at the top, ~90-100 below the page's top edge.
_ENTRY_SIZE, _TITLE_SIZE = 12.0, 24.0
_ENTRY_BOX, _NEW_ENTRY_GAP = 20.4, 24.0
_TITLE_TOP = (88.0, 115.0)  # a chapter title's top, from the page's top edge (93-94 in real summaries)


def _sized_chars(page) -> List[Tuple[float, float, float, float, float, float]]:
    """(size, left, bottom, right, top, baseline) of each character on a pdfium page drawn in the summary's heading
    color, as its contents entries and chapter titles are (so a note typed in another app, in another color,
    is left out). The size is the real one: a PDF another app rewrote may give every character size 1 and
    scale it instead."""
    import ctypes
    import math
    import pypdfium2.raw as raw
    text = page.get_textpage()
    out = []
    for c in range(text.count_chars()):
        rgba = [ctypes.c_uint() for _ in range(4)]
        raw.FPDFText_GetFillColor(text.raw, c, *(ctypes.byref(v) for v in rgba))
        if any(abs(v.value - h) > 12 for v, h in zip(rgba, pdf_builder.HEADING_COLOR)):
            continue
        m = raw.FS_MATRIX()
        raw.FPDFText_GetMatrix(text.raw, c, ctypes.byref(m))
        size = raw.FPDFText_GetFontSize(text.raw, c) * math.sqrt(abs(m.a * m.d - m.b * m.c))
        left, bottom, right, top = text.get_charbox(c)
        x, y = ctypes.c_double(), ctypes.c_double()
        raw.FPDFText_GetCharOrigin(text.raw, c, ctypes.byref(x), ctypes.byref(y))
        if right > left:
            out.append((size, left, bottom, right, top, y.value))
    return out


def _read_pages(path: Path) -> Summary:
    """The layout of a summary PDF that lost its links, from what's drawn on its pages. ValueError when the
    cover's table of contents or the first chapter can't be found, or when the contents entries and the
    chapters' first pages don't pair up one to one: then it isn't a summary the app made, or it was changed
    too much to add to safely."""
    not_found = (f"Couldn't find the table of contents in {path.name}: it doesn't look like a summary made by "
                 "Course Summarizer.")
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception as e:
        raise ValueError(f"Couldn't read {path.name}: {e}") from e
    try:
        n = len(doc)

        def has_title(i: int) -> bool:
            # The topmost 24pt text on the page is where a chapter title sits (a code line drawn as a 24pt
            # heading higher up isn't one, even if its wrapped lines reach that height).
            h = doc[i].get_size()[1]
            tops = [t for s, _, _, _, t, _ in _sized_chars(doc[i]) if abs(s - _TITLE_SIZE) < 0.6]
            return bool(tops) and _TITLE_TOP[0] < h - max(tops) < _TITLE_TOP[1]

        cover_pages = next((i for i in range(1, n - 1) if has_title(i)), None)
        if cover_pages is None:
            raise ValueError(not_found)
        # The entries: 12pt lines on the cover pages, a new entry where the gap from the line above is wide.
        entries: List[List[Tuple[int, List[float]]]] = []
        for i in range(cover_pages):
            # Lines go by the baseline, the same for every character in a line (an apostrophe's box sits
            # well above the rest of its line's).
            lines: List[List] = []  # [baseline, left, right, middles]
            chars = sorted((base, l, r, (b + t) / 2) for s, l, b, r, t, base in _sized_chars(doc[i])
                           if abs(s - _ENTRY_SIZE) < 0.6)
            for base, l, r, mid in reversed(chars):  # top down
                if lines and lines[-1][0] - base < 2:
                    lines[-1][1:3] = [min(lines[-1][1], l), max(lines[-1][2], r)]
                    lines[-1][3].append(mid)
                else:
                    lines.append([base, l, r, [mid]])
            for k, (base, l, r, mids) in enumerate(lines):
                mid = sorted(mids)[len(mids) // 2]
                rect = [l - 4, mid - _ENTRY_BOX / 2, r - 2, mid + _ENTRY_BOX / 2]
                if k and lines[k - 1][0] - base < _NEW_ENTRY_GAP:
                    entries[-1].append((i, rect))
                else:
                    entries.append([(i, rect)])
        last = [rect for e in entries for i, rect in e if i == cover_pages - 1]
        if not last:
            raise ValueError(not_found)
        toc_bottom = min(rect[1] for rect in last)
        starts = [i for i in range(cover_pages, n - 1) if has_title(i)]
    finally:
        doc.close()
    if len(starts) != len(entries):
        raise ValueError(f"{path.name} has {len(entries)} table of contents entries but {len(starts)} chapters, "
                         "so it doesn't look like a summary made by Course Summarizer (or it was changed too much "
                         "to add to).")
    # The old entries get their links back, each to its chapter's first page.
    restore = tuple((i, rect, start) for e, start in zip(entries, starts) for i, rect in e)
    cover = [[(rect, k, []) for k, e in enumerate(entries) for j, rect in e if j == i] for i in range(cover_pages)]
    return Summary(pages=n, cover_pages=cover_pages, chapters=len(entries), toc_bottom=toc_bottom,
                   titles=_entry_titles(path, cover, list(range(len(entries)))), restore=restore, from_pages=True)


def find_layout(target: Path, near: List[Path] = (), course_folder: Optional[Path] = None
                ) -> Tuple[Summary, Optional[Path]]:
    """The layout of the summary PDF `target`, and None; or, when `target` lost its links, the layout of the
    summary it came from and that PDF: one the app made with the same page count (the newest wins), looked
    for in target's own folder and the folders `near` (not their subfolders: one of them may be Downloads or
    the Desktop), and in `course_folder` with its subfolders. When there's no such PDF either, the layout is
    read from target's pages (_read_pages). ValueError when none of these works."""
    try:
        return read_summary(target), None
    except NoLinks:
        pass
    try:
        pages = len(PdfReader(str(target)).pages)
    except Exception as e:
        raise ValueError(f"Couldn't read {target.name}: {e}") from e
    seen, found = set(), []
    folders = [(f, "*.pdf") for f in [target.parent, *near]]
    if course_folder:
        folders.append((course_folder, "**/*.pdf"))
    for folder, pattern in folders:
        for pdf in folder.glob(pattern) if folder.is_dir() else ():
            key = pdf.resolve()
            if key in seen or key == target.resolve():
                continue
            seen.add(key)
            try:
                if len(PdfReader(str(pdf)).pages) == pages:
                    found.append((pdf.stat().st_mtime, pdf, read_summary(pdf)))
            except Exception:
                continue
    if not found:
        return _read_pages(target), None
    _, original, layout = max(found, key=lambda f: f[0])
    return layout, original


class _Overlay(NotebookPDF):
    """The new table of contents entries. Page 1 is drawn over the existing last cover page, so it has no
    background or page number of its own; a page the entries overflow onto is a whole new cover page."""

    def header(self) -> None:
        if self.page_no() > 1:
            super().header()
        else:
            self.set_xy(self.l_margin, self.t_margin)

    def footer(self) -> None:
        if self.page_no() > 1:
            super().footer()


def _notebook(cls=NotebookPDF) -> FPDF:
    pdf = cls(orientation="P", format="A4")
    pdf.set_margins(left=PAGE_MARGIN, top=25, right=PAGE_MARGIN)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf_builder._register_font(pdf)
    pdf_builder._shaping(pdf, False)
    return pdf


def _toc_overlay(summary: Summary, titles: List[str]) -> PdfReader:
    """The new chapters' table of contents entries, numbered on from the existing ones. Each entry links to
    the URI "toc:<i>" (its place in `titles`), for add_chapters to turn into a link to that chapter."""
    pdf = _notebook(_Overlay)
    pdf.page_offset = summary.cover_pages - 1
    pdf.add_page()
    pdf.set_y(pdf.h - summary.toc_bottom * _PT_TO_MM)
    for i, title in enumerate(titles):
        pdf_builder._write_toc_item(pdf, summary.chapters + 1 + i, title, f"{_URI_PREFIX}{i}")
    return PdfReader(io.BytesIO(pdf.output()))


def _page_numbers(numbers: List[Tuple[int, bool]]) -> PdfReader:
    """One page per (number, is the back cover): the footer's page number on its page color, to draw
    over a page whose number moved."""
    pdf = FPDF(orientation="P", format="A4")
    pdf.set_margins(left=PAGE_MARGIN, top=25, right=PAGE_MARGIN)
    pdf.set_auto_page_break(False)
    pdf_builder._register_font(pdf)
    for number, back in numbers:
        pdf.add_page()
        pdf.set_fill_color(*(pdf_builder.BACK_COVER_BG if back else pdf_builder.PAGE_BG))
        pdf.rect(0, pdf.h - 13, pdf.w, 10, style="F")
        pdf.set_y(-12)
        pdf.set_font(pdf_builder.FONT_FAMILY, size=9)
        pdf.set_text_color(*pdf_builder.RULE_COLOR)
        pdf.cell(0, 8, str(number), align="C")
    return PdfReader(io.BytesIO(pdf.output()))


def _strip_annots(page) -> list:
    """The page's annotations, removed from it (so copying the page doesn't drag their targets along)."""
    annots = [a.get_object() for a in page.get("/Annots") or []]
    if "/Annots" in page:
        del page[NameObject("/Annots")]
    return annots


def _link(rect, target: int, xyz: list) -> Link:
    args = [None if x is None or type(x).__name__ == "NullObject" else float(x) for x in (xyz[1:4] + [None] * 3)[:3]]
    return Link(rect=tuple(rect), target_page_index=target, fit=Fit.xyz(*args), border=[0, 0, 0])


def add_chapters(target: Path, sections: List[str], titles: List[str], course_name: str,
                 work_dir: Path, summary: Optional[Summary] = None, original: Optional[Path] = None) -> Path:
    """Adds the chapters (Markdown `sections`, one per title, as pipeline.run makes them, without the
    cover) to the summary PDF `target`, in place. `summary` is its layout (read from it when None). For a
    PDF that lost its links, `summary` and `original` come from find_layout: the links of the summary it
    came from are put back on its pages too. Returns `target`."""
    summary = summary or read_summary(target)
    overlay = _toc_overlay(summary, titles)
    extra = len(overlay.pages) - 1  # cover pages the longer table of contents added
    first_new = summary.pages - 1 + extra  # where the new chapters start: before the back cover

    # The new chapters, numbered on from the PDF's last chapter page. Page 1 is a blank stand-in for the
    # cover, so the "back to the first page" link in each chapter's header has a page to point at.
    work_dir.mkdir(parents=True, exist_ok=True)
    part_path = work_dir / "added_chapters.pdf"
    starts: List[int] = []
    build_pdf([""] + list(sections), part_path, course_name=course_name, chapter_titles=titles,
              page_offset=first_new - 1, back_cover=False, chapter_starts=starts)
    part = PdfReader(str(part_path))
    part_index = {p.indirect_reference.idnum: i for i, p in enumerate(part.pages)}

    def final(j: int) -> int:  # page j of the new part -> its place in the result
        return 0 if j == 0 else first_new + j - 1

    writer = PdfWriter(clone_from=str(target))
    links: List[Tuple[int, Link]] = []
    if original:  # its old links, from the summary it came from (same pages, so same places)
        source = PdfReader(str(original))
        source_index = {p.indirect_reference.idnum: i for i, p in enumerate(source.pages)}
        for i, page in enumerate(source.pages):
            for rect, d, xyz in _links(page, source_index):
                writer.add_annotation(i, _link(rect, d, xyz))
    for i, rect, start in summary.restore:  # or the contents links, found from its pages
        writer.add_annotation(i, _link(rect, start, []))

    # The table of contents: entries over the last cover page, and any overflow as new cover pages.
    last_cover = summary.cover_pages - 1
    for k, page in enumerate(overlay.pages):
        for annot in _strip_annots(page):
            uri = str((annot.get("/A") or {}).get("/URI", ""))
            if uri.startswith(_URI_PREFIX):
                i = int(uri[len(_URI_PREFIX):])
                links.append((last_cover + k, _link([float(x) for x in annot["/Rect"]], final(starts[i] - 1), [])))
        if k == 0:
            writer.pages[last_cover].merge_page(page)
        else:
            writer.insert_page(page, last_cover + k)

    for j, page in enumerate(part.pages[1:], start=1):
        page_links = _links(page, part_index)
        _strip_annots(page)
        writer.insert_page(page, final(j))
        links += [(final(j), _link(rect, final(d), xyz)) for rect, d, xyz in page_links]

    # Old pages that moved get their printed numbers redrawn: the back cover always (the new chapters
    # go before it), and every page after the cover when the table of contents took another page.
    back = len(writer.pages) - 1
    moved = [*range(summary.cover_pages + extra, first_new), back] if extra else [back]
    numbers = _page_numbers([(i + 1, i == back) for i in moved])
    for i, page in zip(moved, numbers.pages):
        writer.pages[i].merge_page(page)

    for page_number, link in links:
        writer.add_annotation(page_number, link)

    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=work_dir)
    os.close(fd)
    with open(tmp, "wb") as f:
        writer.write(f)
    try:
        shutil.copyfile(tmp, target)  # copied, not moved: the target may be on another drive
    finally:
        os.unlink(tmp)
        part_path.unlink(missing_ok=True)
    return target
