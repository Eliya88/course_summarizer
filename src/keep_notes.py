"""Carries highlights and notes made in a PDF reader from the previous summary
into a rebuilt one.

A rebuild writes a new file, so the reader's annotations in the old one would
be lost. Each annotation is anchored to the text lines or figure it covers
(or the nearest line, for a pen stroke in the margin). The same lines are looked up in
the new PDF: on the same page when nothing before them changed, or on a later
page when a lecture was added before them or a heading moved. The annotation
is copied there, shifted by the distance its lines moved. Lines whose text
changed (a lecture made again, say) can't be found, so annotations on them are
left out and their pages reported.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, FloatObject, NameObject

# Annotations the app draws itself (links) or that only belong to another
# annotation (a note's pop-up window, copied along with its owner).
_NOT_NOTES = {"/Link", "/Popup", "/Widget"}
# Running chapter name above, page number below: they differ between builds,
# so lines there never anchor anything. Points from the page's bottom/top.
_FOOTER_BAND, _HEADER_BAND = 45, 62
# A single short line ("נושאים:", "1.") repeats across the PDF, so it only
# anchors a note when a neighbouring line matches too.
_MIN_ALONE_CHARS = 12


@dataclass
class _Line:
    key: str  # the line's text without whitespace
    bottom: float
    top: float


@dataclass
class Result:
    kept: int
    lost_pages: List[int]  # 1-based pages of the previous PDF, one per note left out
    error: Optional[Exception] = None  # set when this previous PDF couldn't be read or carried


def count_notes(pdf_path: Path) -> int:
    try:
        reader = PdfReader(pdf_path)
        return sum(1 for page in reader.pages for a in page.get("/Annots") or []
                   if a.get_object().get("/Subtype") not in _NOT_NOTES)
    except Exception:
        return 0


def _page_lines(page: pdfium.PdfPage) -> List[_Line]:
    """The page's body text lines and figures, top to bottom."""
    height = page.get_size()[1]
    textpage = page.get_textpage()
    chars = []  # (index, char, bottom, top)
    for i in range(textpage.count_chars()):
        ch = chr(pdfium_c.FPDFText_GetUnicode(textpage.raw, i))
        if ch.isspace() or ch == "\x00":
            continue
        _, bottom, _, top = textpage.get_charbox(i, loose=True)
        if top > bottom and _FOOTER_BAND < (bottom + top) / 2 < height - _HEADER_BAND:
            chars.append((i, ch, bottom, top))
    textpage.close()

    # Loose boxes give every character on a line the same height, so a line is
    # the run of characters whose centres fall inside the first one's box.
    chars.sort(key=lambda c: -(c[2] + c[3]))
    groups: List[list] = []
    for c in chars:
        if groups and groups[-1][0][2] <= (c[2] + c[3]) / 2 <= groups[-1][0][3]:
            groups[-1].append(c)
        else:
            groups.append([c])
    lines = [_Line(key="".join(c[1] for c in sorted(g)),
                   bottom=min(c[2] for c in g), top=max(c[3] for c in g)) for g in groups]

    # A slide figure counts as one "line", keyed by its image data, so a pen
    # stroke drawn on a figure (maybe on a page with no text) follows it. The
    # data with zlib undone (a JPEG's stays as it is): how hard a build
    # compresses a figure doesn't change which figure it is.
    for image in _images(page):
        left, bottom, right, top = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
        if not pdfium_c.FPDFPageObj_GetBounds(image, left, bottom, right, top):
            continue
        size = pdfium_c.FPDFImageObj_GetImageDataDecoded(image, None, 0)
        data = (ctypes.c_ubyte * size)()
        pdfium_c.FPDFImageObj_GetImageDataDecoded(image, data, size)
        digest = hashlib.sha1(bytes(data)).hexdigest()[:16]
        lines.append(_Line(key=f"image:{digest}", bottom=bottom.value, top=top.value))
    return sorted(lines, key=lambda ln: -ln.top)


def _images(page: pdfium.PdfPage, form=None, depth: int = 0) -> Iterator:
    """The page's image objects (raw handles), inside form XObjects too. Only
    each object's type is looked at: a page's thousands of text objects
    aren't wrapped in Python objects."""
    if form is None:
        count, get, parent = pdfium_c.FPDFPage_CountObjects, pdfium_c.FPDFPage_GetObject, page.raw
    else:
        count, get, parent = pdfium_c.FPDFFormObj_CountObjects, pdfium_c.FPDFFormObj_GetObject, form
    for i in range(max(count(parent), 0)):
        obj = get(parent, i)
        kind = pdfium_c.FPDFPageObj_GetType(obj)
        if kind == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            yield obj
        elif kind == pdfium_c.FPDF_PAGEOBJ_FORM and depth < 14:
            yield from _images(page, obj, depth + 1)


def _page_text(page: pdfium.PdfPage) -> str:
    """All the page's text without whitespace. Each line's key is a piece of it."""
    textpage = page.get_textpage()
    try:
        return "".join(textpage.get_text_range().split()).replace("\x00", "")
    finally:
        textpage.close()


def _lines_of(pdf_path: Path, pages: Optional[Set[int]] = None,
              wanted: Optional[Set[str]] = None) -> Dict[int, List[_Line]]:
    """page -> _page_lines, for `pages` (all if None). With `wanted`, a page
    is read in full only if one of those keys could be a line on it (its text
    holds the key, or it has an image when an image is wanted); the others
    come back with no lines."""
    text_keys = [k for k in wanted or () if not k.startswith("image:")]
    want_images = any(k.startswith("image:") for k in wanted or ())
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        out = {}
        for i in sorted(range(len(doc)) if pages is None else pages):
            page = doc[i]
            if wanted is not None:
                text = _page_text(page)
                if not (any(k in text for k in text_keys) or (want_images and next(_images(page), None))):
                    out[i] = []
                    continue
            out[i] = _page_lines(page)
        return out
    finally:
        doc.close()


def _all_lines(pdf_path: Path) -> List[List[_Line]]:
    lines = _lines_of(pdf_path)
    return [lines[i] for i in range(len(lines))]


def _anchor(lines: List[_Line], rect: List[float]) -> Optional[Tuple[int, int]]:
    """Index range [first, last] of the lines a note covers, else the nearest line."""
    y0, y1 = min(rect[1], rect[3]), max(rect[1], rect[3])
    covered = [i for i, ln in enumerate(lines)
               if min(ln.top, y1) - max(ln.bottom, y0) >= 0.5 * min(ln.top - ln.bottom, y1 - y0)]
    if covered:
        return covered[0], covered[-1]
    if not lines:
        return None
    mid = (y0 + y1) / 2
    i = min(range(len(lines)), key=lambda k: abs((lines[k].bottom + lines[k].top) / 2 - mid))
    return i, i


def _find(old: List[_Line], first: int, last: int, new_pages: List[List[_Line]],
          index: Dict[str, List[Tuple[int, int]]], expected_page: int) -> Optional[Tuple[int, float]]:
    """(new page, vertical shift) where the old lines first..last appear again."""
    keys = [ln.key for ln in old[first:last + 1]]
    before = old[first - 1].key if first > 0 else None
    after = old[last + 1].key if last + 1 < len(old) else None
    best = None
    for page, j in index.get(keys[0], ()):
        lines = new_pages[page]
        if [ln.key for ln in lines[j:j + len(keys)]] != keys:
            continue
        context = ((before is not None and j > 0 and lines[j - 1].key == before)
                   + (after is not None and j + len(keys) < len(lines) and lines[j + len(keys)].key == after))
        if not context and sum(map(len, keys)) < _MIN_ALONE_CHARS:
            continue
        shift = lines[j].top - old[first].top
        score = (-context, abs(page - expected_page), abs(shift))
        if best is None or score < best[0]:
            best = (score, page, shift)
    return (best[1], best[2]) if best else None


def _shift(obj, dy: float) -> None:
    """Moves an annotation's coordinates (every y in its point lists) by dy."""
    def moved(points):
        return ArrayObject(FloatObject(float(v) + (dy if k % 2 else 0)) for k, v in enumerate(points))

    for key in ("/Rect", "/QuadPoints", "/Vertices", "/L", "/CL"):
        if key in obj:
            obj[NameObject(key)] = moved(obj[key])
    if "/InkList" in obj:
        obj[NameObject("/InkList")] = ArrayObject(moved(stroke) for stroke in obj["/InkList"])


def _signature(note) -> tuple:
    """What makes two notes the same one: kind, place (to the point) and text."""
    rect = tuple(round(float(v)) for v in note.get("/Rect", ()))
    return str(note.get("/Subtype")), rect, str(note.get("/Contents", ""))


def carry_notes(old_pdf: Path, new_pdf: Path) -> Result:
    """Copies old_pdf's highlights and notes into new_pdf, in place. A note that's already
    there (same kind, place and text) isn't added again, so notes from several old PDFs can
    be carried into one."""
    result = carry_notes_many([old_pdf], new_pdf)[0]
    if result.error is not None:
        raise result.error
    return result


@dataclass
class _Source:
    notes: list  # (old page, annotation ref)
    pages: Dict[int, List[_Line]]  # the old PDF's lines, on the pages that have notes
    anchors: list  # per note, the range of old lines it covers, or None


def _read_source(old_pdf: Path) -> _Source:
    reader = PdfReader(old_pdf)
    notes = [(p, a) for p, page in enumerate(reader.pages) for a in page.get("/Annots") or []
             if a.get_object().get("/Subtype") not in _NOT_NOTES]
    # Only the pages with notes are read: a few, out of hundreds.
    pages = _lines_of(old_pdf, {p for p, _ in notes}) if notes else {}
    anchors = [_anchor(pages[p], [float(v) for v in ref.get_object()["/Rect"]]) for p, ref in notes]
    return _Source(notes, pages, anchors)


def carry_notes_many(old_pdfs: Sequence[Path], new_pdf: Path) -> List[Result]:
    """carry_notes from each of old_pdfs in turn, reading and writing new_pdf once.
    One Result per old PDF; one that couldn't be read or carried has its error
    in it, and the others' notes still go in."""
    results: List[Result] = []
    sources: List[Optional[_Source]] = []
    for old_pdf in old_pdfs:
        try:
            sources.append(_read_source(old_pdf))
            results.append(Result(0, []))
        except Exception as e:
            sources.append(None)
            results.append(Result(0, [], error=e))
    if not any(src and src.notes for src in sources):
        return results

    # _find looks for a note's lines starting from its first one, so only a
    # new page that could hold one of those first lines is read in full.
    wanted = {src.pages[p][a[0]].key for src in sources if src
              for (p, _), a in zip(src.notes, src.anchors) if a}
    new_lines = _lines_of(new_pdf, wanted=wanted)
    new_pages = [new_lines[i] for i in range(len(new_lines))]
    index: Dict[str, List[Tuple[int, int]]] = {}
    for p, lines in enumerate(new_pages):
        for j, ln in enumerate(lines):
            index.setdefault(ln.key, []).append((p, j))

    writer = PdfWriter(clone_from=new_pdf)
    present: Dict[int, set] = {}  # new page -> the notes on it, so carrying twice adds nothing twice
    for src, result in zip(sources, results):
        if src and src.notes:
            try:
                result.kept, result.lost_pages = _carry(src, new_pages, index, writer, present)
            except Exception as e:
                result.error = e

    tmp = new_pdf.with_name(new_pdf.stem + ".notes.tmp.pdf")
    with open(tmp, "wb") as f:
        writer.write(f)
    os.replace(tmp, new_pdf)
    return results


def _carry(src: _Source, new_pages: List[List[_Line]], index: Dict[str, List[Tuple[int, int]]],
           writer: PdfWriter, present: Dict[int, set]) -> Tuple[int, List[int]]:
    """Adds one old PDF's notes to writer: (kept, lost pages)."""
    notes, old_pages = src.notes, src.pages
    page_offset, kept, lost, copies = 0, 0, [], {}
    for (p, ref), anchor in zip(notes, src.anchors):
        note = ref.get_object()
        found = anchor and _find(old_pages[p], *anchor, new_pages, index, p + page_offset)
        if not found:
            lost.append(p + 1)
            continue
        new_page, dy = found
        page_offset = new_page - p
        page = writer.pages[new_page]
        if "/Annots" not in page:
            page[NameObject("/Annots")] = ArrayObject()
        annots = page["/Annots"].get_object()
        there = present.setdefault(new_page, {_signature(a.get_object()) for a in annots})

        copy = note.clone(writer, force_duplicate=True, ignore_fields=("/P", "/Popup", "/Parent", "/IRT"))
        _shift(copy, dy)
        if _signature(copy) in there:  # carried in already, from this PDF or another one
            kept += 1
            continue
        there.add(_signature(copy))
        copy[NameObject("/P")] = page.indirect_reference
        copy_ref = writer._add_object(copy)
        annots.append(copy_ref)
        copies[id(note)] = copy_ref
        if "/Popup" in note:  # the note's comment window
            popup = note["/Popup"].get_object().clone(writer, force_duplicate=True,
                                                      ignore_fields=("/P", "/Parent"))
            _shift(popup, dy)
            popup[NameObject("/P")] = page.indirect_reference
            popup[NameObject("/Parent")] = copy_ref
            copy[NameObject("/Popup")] = writer._add_object(popup)
            annots.append(copy["/Popup"])
        kept += 1

    # A reply to a note points at the note it answers.
    for p, ref in notes:
        note = ref.get_object()
        if "/IRT" in note and id(note) in copies and id(note["/IRT"].get_object()) in copies:
            copies[id(note)].get_object()[NameObject("/IRT")] = copies[id(note["/IRT"].get_object())]
    return kept, lost
