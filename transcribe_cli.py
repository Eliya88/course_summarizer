"""Command-line front end to src/transcribe.py, used by the macOS app's Transcribe tab
(the Qt app calls src/transcribe.py directly).

    python transcribe_cli.py config                       # print the cluster settings as JSON
    python transcribe_cli.py config host=cluster-login user=me  # change some, print them all
    python transcribe_cli.py check                        # can the cluster be reached and is it set up?
    python transcribe_cli.py setup                        # upload cluster/ and run setup.sh there
    python transcribe_cli.py list --course DIR            # recordings with no transcript yet, as JSON
    python transcribe_cli.py run --course DIR [FILE ...]  # transcribe them (all pending if no FILE)

Machine-readable lines start with "@@" so the app can tell them from the log:
    @@CONFIG@@ {...}    @@RESULT@@ {"ok": bool, "message": str}    @@LIST@@ [...]
    @@STATUS@@ text     @@ROW@@ {"row": i, "status": str, "fraction": float | null}
Ctrl-C (SIGINT) stops a run or setup; jobs already on the cluster keep going and the next run resumes them.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import unicodedata
from dataclasses import asdict, fields
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

from src import transcribe  # noqa: E402
from src.transcribe import Cluster  # noqa: E402
from src.config import _TRANSCRIPT_DIR_NAMES  # noqa: E402

_out_lock = threading.Lock()


def emit(tag: str, payload) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    with _out_lock:
        sys.stdout.write(f"@@{tag}@@ {text}\n")
        sys.stdout.flush()


def cmd_config(pairs: list[str]) -> int:
    cluster = Cluster.load()
    names = {f.name for f in fields(Cluster)}
    for pair in pairs:
        key, _, value = pair.partition("=")
        if key not in names:
            print(f"Unknown setting: {key}", file=sys.stderr)
            return 2
        setattr(cluster, key, value.strip())
    if pairs:
        cluster.save()
    emit("CONFIG", {**asdict(cluster), "problems": cluster.problems()})
    return 0


def cmd_check() -> int:
    cluster = Cluster.load()
    if problems := cluster.problems():
        emit("RESULT", {"ok": False, "message": " ".join(problems)})
        return 1
    ok, message = transcribe.check_cluster(cluster)
    emit("RESULT", {"ok": ok, "message": message})
    return 0 if ok else 1


def cmd_setup() -> int:
    cluster = Cluster.load()
    if problems := cluster.problems():
        emit("RESULT", {"ok": False, "message": " ".join(problems)})
        return 1
    stop = threading.Event()
    result: list = []
    worker = threading.Thread(target=lambda: result.append(
        transcribe.set_up_cluster(cluster, lambda text: emit("STATUS", text), stop.is_set)), daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        stop.set()
        emit("RESULT", {"ok": False, "message": "Stopped watching. The setup goes on on the cluster."})
        return 1
    ok, message = result[0] if result else (False, "Setup ended without a result.")
    emit("RESULT", {"ok": ok, "message": message})
    return 0 if ok else 1


def _pending(course: Path) -> list[Path]:
    return transcribe.pending(course)


def cmd_list(course: Path) -> int:
    emit("LIST", [{"path": str(p), "name": p.name, "size": p.stat().st_size} for p in _pending(course)])
    return 0


def _use_course_transcripts_folder(course: Path) -> None:
    """If the course already has a transcripts folder (e.g. תמלולים next to the lectures), new
    transcripts go there too. main.py reads only one transcripts folder per course (the first by
    path), so a second Transcripts folder inside Recordings would hide one set from the other."""
    existing = sorted(d for d in course.rglob("*")
                      if d.is_dir() and unicodedata.normalize("NFC", d.name).strip().lower() in _TRANSCRIPT_DIR_NAMES)
    if existing:
        transcribe.transcripts_dir = lambda video: existing[0]


def cmd_run(course: Path, files: list[str]) -> int:
    cluster = Cluster.load()
    if problems := cluster.problems():
        emit("RESULT", {"ok": False, "message": " ".join(problems)})
        return 1
    if missing := transcribe.missing_tools():
        emit("RESULT", {"ok": False, "message": " ".join(missing)})
        return 1
    _use_course_transcripts_folder(course)
    transcribe.ensure_transcripts(course)  # Recordings/ and Transcripts/ exist from the first run
    videos = [Path(f) for f in files] if files else _pending(course)
    if not videos:
        emit("RESULT", {"ok": True, "message": "Nothing to transcribe: every recording has a transcript."})
        return 0
    emit("LIST", [{"path": str(p), "name": p.name, "size": p.stat().st_size} for p in videos])

    run = transcribe.TranscribeRun(videos, cluster,
                                   lambda i, status, fraction: emit("ROW", {"row": i, "status": status,
                                                                            "fraction": fraction}))
    worker = threading.Thread(target=run.run, daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        run.stop()
        worker.join(30)
        emit("RESULT", {"ok": False, "message": "Stopped. Jobs already on the cluster keep running; "
                                                "Transcribe again picks them up."})
        return 1
    for path, error in run.errors.items():
        print(f"FAILED {Path(path).name}: {error}")
    done = len(videos) - len(run.errors)
    emit("RESULT", {"ok": not run.errors,
                    "message": f"{done} of {len(videos)} transcribed." + (f" {len(run.errors)} failed." if run.errors else ""),
                    "errors": {Path(p).name: e for p, e in run.errors.items()}})
    return 0 if not run.errors else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe lecture recordings on a Slurm GPU cluster.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config").add_argument("pairs", nargs="*", metavar="key=value")
    sub.add_parser("check")
    sub.add_parser("setup")
    for name in ("list", "run"):
        p = sub.add_parser(name)
        p.add_argument("--course", required=True, type=Path)
        if name == "run":
            p.add_argument("files", nargs="*")
    args = parser.parse_args()

    if args.cmd == "config":
        return cmd_config(args.pairs)
    if args.cmd == "check":
        return cmd_check()
    if args.cmd == "setup":
        return cmd_setup()
    if not args.course.is_dir():
        emit("RESULT", {"ok": False, "message": f"No such folder: {args.course}"})
        return 1
    return cmd_list(args.course) if args.cmd == "list" else cmd_run(args.course, args.files)


if __name__ == "__main__":
    sys.exit(main())
