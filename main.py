"""CLI entrypoint.

Usage:
    python main.py --course-dir "../NLP"                  # auto-discover, no YAML needed
    python main.py --course-dir "../NLP" --no-cache
    python main.py --course-dir "../NLP" --rebuild 3     # make lecture 3 again, the rest from the cache
    python main.py --course-dir "../NLP" --lectures 3-5  # only lectures 3 to 5 -> NLP_summary_L3-5.pdf (3- = 3 to the end)
    python main.py --course-dir "../NLP" --combine       # the whole course from what's summarized, no API calls
    python main.py --course-dir "../NLP" --lectures 8-9 --add-to "NLP_summary_L1-7.pdf"  # add them to that PDF
    python main.py --course-dir "../NLP" --fresh-pdf     # don't carry the old PDF's highlights and notes over
    python main.py --course-dir "../NLP" --with-exercises # also summarize exercise/tutorial units
    python main.py --course-dir "../NLP" --with-tests     # add a past-exam practice page after each chapter
    python main.py --course courses/data_science.yaml     # or use a hand-written YAML config
    python main.py --book "book.pdf" --chapters 1-5 --focus "ex1.pdf"  # chapters of a textbook, focused on an assignment
    python main.py --list-pdfs "Data Science/Lectures"   # helper to write configs

Lecture transcripts (.txt) in a "Transcript(s)" folder anywhere in the course
folder are always used: "L1.txt" joins the lecture PDF starting with "L1", and
one with no matching PDF is summarized on its own. A leading "_" skips one.
"""
from __future__ import annotations

import argparse
import glob
import logging
import shutil
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

# Windows consoles default to cp1252, which can't encode Hebrew section
# titles Claude returns - force UTF-8 so progress prints don't crash mid-run.
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

# pypdf warns about every font with a duplicated /ToUnicode entry (common in
# big textbooks); harmless, and it buries the progress output.
logging.getLogger("pypdf").setLevel(logging.ERROR)


from src.config import (attach_transcripts, discover_book_config, discover_course_config, lecture_numbers,
                        load_course_config, parse_chapters, parse_range, range_label)
from src.add_to_pdf import add_chapters, find_layout, title_key
from src.keep_notes import carry_notes_many, count_notes
from src.pdf_builder import build_pdf
from src.pipeline import is_cached, run
from src import usage


def list_pdfs(dir_path: str) -> None:
    p = Path(dir_path)
    if not p.exists():
        print(f"No such directory: {p}")
        return
    for f in sorted(p.glob("*.pdf")):
        print(f"      - \"{f.name}\"")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build one summary PDF from a course's lectures + exercises.")
    parser.add_argument("--course-dir", type=str, help="Path to a course folder containing Lectures/Exercises subfolders - auto-discovers units, no YAML needed")
    parser.add_argument("--course", type=str, help="Path to a course YAML config, e.g. courses/data_science.yaml")
    parser.add_argument("--no-cache", action="store_true", help="Re-call Claude for every unit even if a cached result exists")
    parser.add_argument("--rebuild", type=str, help="Lecture (or chapter) numbers to make again, ignoring their cache, e.g. 3 or 2,4 (L3 - Intro.pdf is lecture 3)")
    parser.add_argument("--lectures", type=str, help="Only these lectures: 3, 3-5, or 3- (3 to the end). The PDF is named <course>_summary_L3-5.pdf")
    parser.add_argument("--combine", action="store_true", help="One PDF of the whole course from the lectures already summarized (no Claude calls), with the highlights from the range PDFs")
    parser.add_argument("--with-exercises", action="store_true", help="Also summarize exercise/tutorial units (lectures only by default)")
    parser.add_argument("--with-tests", action="store_true", help="After each chapter, add a practice page with a question from the course's past exams and a worked solution (needs an exams folder in the course directory)")
    parser.add_argument("--book", type=str, help="Path to a textbook PDF with chapter bookmarks - summarizes the --chapters given, shorter than a regular run")
    parser.add_argument("--chapters", type=str, help="With --book: chapter numbers, e.g. 1-5 or 1,3,5")
    parser.add_argument("--focus", type=str, help="With --book: an assignment PDF the summary should go deep on")
    parser.add_argument("--add-to", type=str, metavar="PDF", help="Add the lectures (or chapters) made now to this summary PDF, made earlier by the app on this computer or another: its pages, highlights and notes stay as they are, and its table of contents and page numbers carry on")
    parser.add_argument("--fresh-pdf", action="store_true", help="Don't carry the highlights and notes made in the previous summary PDF into the new one")
    parser.add_argument("--instructions", type=str, help='Extra instructions for the model, e.g. "Explain unfamiliar words in a footnote"')
    parser.add_argument("--model", type=str, help="Override the Claude model (default: claude-haiku-5-5, or the YAML's model:)")
    parser.add_argument("--list-pdfs", type=str, metavar="DIR", help="List PDFs in DIR formatted for a course YAML, then exit")
    args = parser.parse_args(argv)

    if args.list_pdfs:
        list_pdfs(args.list_pdfs)
        return

    if sum(map(bool, (args.course_dir, args.course, args.book))) != 1:
        parser.error("give exactly one of --course-dir, --course or --book (or use --list-pdfs to help write a config)")
    if args.book and not args.chapters:
        parser.error("--book needs --chapters, e.g. --chapters 1-5")
    if (args.chapters or args.focus) and not args.book:
        parser.error("--chapters and --focus only work with --book")
    if (args.lectures or args.combine) and args.book:
        parser.error("--lectures and --combine work with a course, not --book")
    if args.combine and (args.lectures or args.no_cache or args.rebuild):
        parser.error("--combine builds the whole course from what's already summarized; "
                     "it doesn't go with --lectures, --no-cache or --rebuild")

    add_to = None
    if args.add_to:
        if args.combine:
            parser.error("--add-to adds the lectures made now; it doesn't go with --combine")
        if not (args.lectures or args.chapters):
            parser.error("--add-to needs the lectures (--lectures) or chapters (--chapters) to add, so the ones "
                         "already in the PDF aren't made again")
        add_to = Path(args.add_to)
        if not add_to.is_file():
            parser.error(f"--add-to: no such file: {add_to}")
        # If it lost its links, the summary it came from is looked for next to it, next to the book, and
        # anywhere in the course folder.
        try:
            existing, original = find_layout(add_to, near=[Path(args.book).parent] if args.book else [],
                                             course_folder=Path(args.course_dir) if args.course_dir else None)
        except ValueError as e:
            sys.exit(str(e))
        if original:
            print(f"{add_to.name} has no clickable table of contents (exported from another app?): "
                  f"reading its layout from the summary it came from, {original}")
        elif existing.from_pages:
            print(f"{add_to.name} has no clickable table of contents (exported from another app?): reading its "
                  "layout from its pages")
        print(f"Adding to {add_to.name}: it has {existing.chapters} chapters and {existing.pages} pages.")
        if not any(existing.titles):
            print(f"  (the chapter names in {add_to.name} can't be read, so check that the lectures you chose "
                  "aren't in it already)")
        elif existing.from_pages:
            print(f"  (the chapter names in {add_to.name} may not be read correctly, so check that the lectures "
                  "you chose aren't in it already)")

    load_dotenv()

    if args.course_dir:
        course = discover_course_config(Path(args.course_dir))
    elif args.book:
        course = discover_book_config(Path(args.book), args.chapters,
                                      Path(args.focus) if args.focus else None)
    else:
        course = load_course_config(Path(args.course))

    if args.model:
        course.model = args.model
    course.instructions = (args.instructions or "").strip()
    if not args.book and (n_transcripts := attach_transcripts(course)):
        print(f"  Transcripts: {n_transcripts} from {course.transcripts_dir}")

    if not args.with_exercises:
        excluded = [u for u in course.units if not (u.lecture_files or u.transcript_files)]
        course.units = [u for u in course.units if u.lecture_files or u.transcript_files]
        for u in excluded:
            print(f"  skipping exercise unit (pass --with-exercises to include): {u.name}")

    # Lecture ranges, Combine and --rebuild all go by lecture numbers ("L3 - Intro.pdf" is 3).
    numbers = lecture_numbers(course.units)
    places = list(range(1, len(course.units) + 1))  # 1-based places in course.units to make
    part = ""  # "L3-5" for a range run: in the title and the file name
    if args.lectures:
        last = max((n for n, u in zip(numbers, course.units) if n and (u.lecture_files or u.transcript_files)),
                   default=0)
        try:
            wanted = set(parse_range(args.lectures, last))
        except ValueError as e:
            parser.error(str(e))
        places = [p for p, n in zip(places, numbers) if n in wanted]
        if not places:
            parser.error(f"--lectures {args.lectures}: the course has no such lecture "
                         f"(its lectures are {range_label([n for n in numbers if n]) if any(numbers) else 'none'})")
        part = range_label([numbers[p - 1] for p in places])
    elif args.combine:
        skipped = [u.name for u in course.units if not is_cached(course, u)]
        places = [p for p, u in zip(places, course.units) if is_cached(course, u)]
        if skipped:
            print(f"Skipped (not summarized yet): {', '.join(skipped)}")
        if not places:
            sys.exit("Nothing to combine yet: summarize some lectures first.")

    rebuild_numbers = set(parse_chapters(args.rebuild)) if args.rebuild else set()
    if unknown := sorted(rebuild_numbers - set(numbers)):
        parser.error(f"--rebuild {args.rebuild}: the course has no lecture {unknown[0]}")
    rebuild = frozenset(p for p, n in zip(range(1, len(numbers) + 1), numbers) if n in rebuild_numbers)
    units = [course.units[p - 1] for p in places]
    title = f"{course.course_name} {part}".strip()
    if add_to and (already := [u.name for u in units if title_key(u.name) in existing.titles]):
        sys.exit(f"Already in {add_to.name}: {', '.join(already)}. Choose lectures (or chapters) "
                 "that aren't in it yet.")

    print(f"Course: {title}  |  model: {course.model}  |  units: {len(units)}")
    if args.with_tests:
        n_exams = len(course.exam_paths())
        print(f"  [--with-tests] flag: {n_exams} past-exam PDF(s) from "
              f"{course.exams_dir if course.exams_dir else 'no exams folder found'}")
    for p in sorted(rebuild):
        print(f"  [--rebuild] making lecture {numbers[p - 1]} again: {course.units[p - 1].name}")

    started = time.time()
    status, final_pdf = "failed", None
    try:
        sections = run(
            course,
            use_cache=not args.no_cache,
            with_tests=args.with_tests,
            rebuild=rebuild,
            select=places,
            cached_only=args.combine,
            title=title,
        )

        if add_to:
            course.output_dir.mkdir(parents=True, exist_ok=True)
            backup = course.output_dir / f"{add_to.stem}_before_adding.pdf"
            shutil.copy2(add_to, backup)
            print(f"Adding {len(units)} new to {add_to.name} (the PDF as it was is saved as {backup})...")
            try:
                add_chapters(add_to, sections[1:], [u.name for u in units], course.course_name, course.output_dir,
                             summary=existing, original=original)
            except PermissionError:
                sys.exit(f"Couldn't write {add_to} - is it open in a PDF reader? "
                         "Close it and run again (the cache makes that quick).")
            print(f"\nDone. Wrote: {add_to}")
            final_pdf, status = str(add_to), "done"
            return

        stem = course.course_name.replace(' ', '_') + "_summary"
        output_path = course.output_dir / (f"{stem}_{part}.pdf" if part else f"{stem}.pdf")
        copy_to = course.root_dir / output_path.name if (args.course_dir or args.book) else None
        # The copy the reader opens (next to the course) is where highlights get saved. Combine also
        # brings along the ones made in the range PDFs (course_summary_L1-4.pdf, ...).
        sources = [copy_to or output_path]
        if args.combine:
            sources += sorted((copy_to or output_path).parent.glob(f"{glob.escape(stem)}_L*.pdf"))
        previous = [b for s in sources if (b := _back_up_notes(s, course.output_dir))] if not args.fresh_pdf else []

        print("Building the PDF...")
        build_pdf(
            sections,
            output_path,
            course_name=title,
            chapter_titles=[u.name for u in units],
        )
        if previous:
            _carry_notes(previous, output_path)
        print(f"\nDone. Wrote: {output_path}")
        if copy_to:
            try:
                shutil.copy2(output_path, copy_to)
            except PermissionError:
                sys.exit(f"Couldn't replace {copy_to} - is it open in a PDF reader? "
                         f"Close it and run again (the cache makes that quick), or copy the new PDF from {output_path}")
            print(f"Copied to: {copy_to}")

        final_pdf = str(copy_to or output_path)
        status = "done"
    except KeyboardInterrupt:
        status = "cancelled"
        raise
    finally:
        # Every run that reached Claude is logged - a failed or cancelled one still cost money.
        usage.write_log(
            course.output_dir.parent / "usage_log.jsonl",
            course=course.course_name,
            course_dir=str(course.root_dir.resolve()),
            model=course.model,
            status=status,
            started=started,
            pdf=final_pdf,
        )


def _back_up_notes(pdf_path: Path, backup_dir: Path) -> Path | None:
    """Saves a copy of the current summary if it has highlights or notes, to carry them over from."""
    if not pdf_path.exists() or not (n := count_notes(pdf_path)):
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{pdf_path.stem}_previous.pdf"
    shutil.copy2(pdf_path, backup)
    print(f"  Your highlights and notes: {n} in {pdf_path.name}, saved a copy as {backup}")
    return backup


def _carry_notes(previous: list[Path], output_path: Path) -> None:
    """Carries the highlights from each saved copy into the new PDF, in one pass."""
    try:
        results = carry_notes_many(previous, output_path)
    except Exception as e:  # never lose the new PDF over this
        print(f"  Couldn't carry your highlights over ({e}). They're still in {', '.join(map(str, previous))}")
        return
    for p, result in zip(previous, results):
        if result.error is not None:
            print(f"  Couldn't carry your highlights over ({result.error}). They're still in {p}")
            continue
        print(f"  Carried {result.kept} highlights and notes into the new PDF.")
        if result.lost_pages:
            pages = ", ".join(map(str, sorted(set(result.lost_pages))))
            print(f"  {len(result.lost_pages)} couldn't be placed - their text changed (old pages {pages}). "
                  f"They're still in {p}")


if __name__ == "__main__":
    main()
