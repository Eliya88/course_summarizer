"""CLI entrypoint.

Usage:
    python main.py --course-dir "../NLP"                  # auto-discover, no YAML needed
    python main.py --course-dir "../NLP" --no-cache
    python main.py --course-dir "../NLP" --with-exercises # also summarize exercise/tutorial units
    python main.py --course-dir "../NLP" --with-tests     # add a past-exam practice page after each chapter
    python main.py --course courses/data_science.yaml     # or use a hand-written YAML config
    python main.py --course courses/data_science.yaml --refresh-context
    python main.py --list-pdfs "Data Science/Lectures"   # helper to write configs
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

# Windows consoles default to cp1252, which can't encode Hebrew section
# titles Claude returns - force UTF-8 so progress prints don't crash mid-run.
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

sys.path.insert(0, str(Path(__file__).parent))

from src.config import discover_course_config, load_course_config
from src.pdf_builder import build_pdf
from src.pipeline import run
from src import usage


def list_pdfs(dir_path: str) -> None:
    p = Path(dir_path)
    if not p.exists():
        print(f"No such directory: {p}")
        return
    for f in sorted(p.glob("*.pdf")):
        print(f"      - \"{f.name}\"")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build one exam-prep PDF from a course's lectures + exercises.")
    parser.add_argument("--course-dir", type=str, help="Path to a course folder containing Lectures/Exercises subfolders - auto-discovers units, no YAML needed")
    parser.add_argument("--course", type=str, help="Path to a course YAML config, e.g. courses/data_science.yaml")
    parser.add_argument("--no-cache", action="store_true", help="Re-call Claude for every unit even if a cached result exists")
    parser.add_argument("--refresh-context", action="store_true", help="Rebuild the full-course text digest even if unchanged")
    parser.add_argument("--with-exercises", action="store_true", help="Also summarize exercise/tutorial units (lectures only by default)")
    parser.add_argument("--with-tests", action="store_true", help="After each chapter, add a practice page with a question from the course's past exams and a worked solution (needs an exams folder in the course directory)")
    parser.add_argument("--model", type=str, help="Override the Claude model (default: claude-haiku-5-5, or the YAML's model:)")
    parser.add_argument("--output-root", type=str, help="Folder that holds per-course output + cache (default: ./output)")
    parser.add_argument("--list-pdfs", type=str, metavar="DIR", help="List PDFs in DIR formatted for a course YAML, then exit")
    args = parser.parse_args()

    if args.list_pdfs:
        list_pdfs(args.list_pdfs)
        return

    if not args.course_dir and not args.course:
        parser.error("--course-dir or --course is required (or use --list-pdfs to help write a config)")

    load_dotenv()

    if args.course_dir:
        course = discover_course_config(
            Path(args.course_dir),
            output_root=Path(args.output_root).expanduser() if args.output_root else None,
        )
    else:
        course = load_course_config(Path(args.course))
        if args.output_root:
            course.output_dir = Path(args.output_root).expanduser().resolve() / course.course_name
    if args.model:
        course.model = args.model

    if not args.with_exercises:
        excluded = [u for u in course.units if not u.lecture_files]
        course.units = [u for u in course.units if u.lecture_files]
        for u in excluded:
            print(f"  skipping exercise unit (pass --with-exercises to include): {u.name}")

    print(f"Course: {course.course_name}  |  model: {course.model}  |  units: {len(course.units)}")
    if args.with_tests:
        n_exams = len(course.exam_paths())
        print(f"  [--with-tests] flag: {n_exams} past-exam PDF(s) from "
              f"{course.exams_dir if course.exams_dir else 'no exams folder found'}")

    started = time.time()
    status, final_pdf = "failed", None
    try:
        sections = run(
            course,
            use_cache=not args.no_cache,
            force_context=args.refresh_context,
            with_tests=args.with_tests,
        )

        output_path = course.output_dir / f"{course.course_name.replace(' ', '_')}_exam_prep.pdf"
        build_pdf(
            sections,
            output_path,
            course_name=course.course_name,
            chapter_titles=[u.name for u in course.units],
        )
        print(f"\nDone. Wrote: {output_path}")
        final_pdf = str(output_path)
        if args.course_dir:
            copy_path = shutil.copy2(output_path, Path(args.course_dir))
            final_pdf = str(copy_path)
            print(f"Copied to: {copy_path}")
        status = "done"
    except KeyboardInterrupt:
        status = "cancelled"
        raise
    finally:
        # Every run is logged - a failed or cancelled one still cost money.
        usage.write_log(
            course.output_dir.parent / "usage_log.jsonl",
            course=course.course_name,
            course_dir=str(Path(args.course_dir).resolve()) if args.course_dir else str(course.root_dir),
            model=course.model,
            status=status,
            started=started,
            pdf=final_pdf,
        )

if __name__ == "__main__":
    main()
