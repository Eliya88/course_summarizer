"""Turns PowerPoint lectures (.pptx, .ppt) into PDFs the pipeline can read: with PowerPoint when it's
installed, else LibreOffice. Each deck is converted once; the PDF is reused until the deck changes."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

TIMEOUT = 300  # seconds for one deck
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Paths come in through the environment, so no quoting can go wrong. 32 = ppSaveAsPDF. PowerPoint is
# closed only if nothing else is open in it (the user may be working in it).
_POWERPOINT = r"""$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
try {
    $deck = $app.Presentations.Open($env:CS_DECK, -1, 0, 0)
    try { $deck.SaveAs($env:CS_PDF, 32) } finally { $deck.Close() }
} finally {
    if ($app.Presentations.Count -eq 0) { $app.Quit() }
}"""


def _powerpoint(deck: Path, pdf: Path) -> None:
    env = {**os.environ, "CS_DECK": str(deck), "CS_PDF": str(pdf)}
    proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _POWERPOINT], env=env,
                          capture_output=True, text=True, errors="replace", timeout=TIMEOUT,
                          stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    if proc.returncode or not pdf.exists():
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-300:] or "PowerPoint didn't write the PDF")


MAC_SOFFICE = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")


# macOS: AppleScript. AppleScript mangles non-ASCII paths (a Hebrew folder name comes through as
# MacRoman), so the deck is copied under an ASCII name into an ASCII-only work folder, converted
# there, and the PDF moved out.
# Paths go in as `on run argv` arguments. PowerPoint for Mac and Keynote are both scriptable;
# Keynote ships with every Mac.
_MAC_POWERPOINT = """on run argv
    set deck to POSIX file (item 1 of argv)
    set out to item 2 of argv
    set wasRunning to application "Microsoft PowerPoint" is running
    with timeout of 900 seconds
        tell application "Microsoft PowerPoint"
            open deck
            set pres to active presentation
            save pres in out as save as PDF
            close pres saving no
            if not wasRunning and (count of presentations) is 0 then quit
        end tell
    end timeout
end run"""

_KEYNOTE = """on run argv
    set deck to POSIX file (item 1 of argv)
    set out to POSIX file (item 2 of argv)
    set wasRunning to application "Keynote" is running
    with timeout of 900 seconds
        tell application "Keynote"
            set doc to open deck
            export doc to out as PDF
            close doc saving no
            if not wasRunning and (count of documents) is 0 then quit
        end tell
    end timeout
end run"""


def _work_dir() -> Path:
    """An ASCII-only folder for the copies (the app's data folder can sit under a Hebrew path)."""
    work = Path.home() / "Library" / "Application Support" / "CourseSummarizer" / "convert"
    work.mkdir(parents=True, exist_ok=True)
    return work


def _osascript(script: str, app: str, deck: Path, pdf: Path) -> None:
    if not Path("/Applications", app + ".app").exists():
        raise RuntimeError(f"{app} isn't installed")
    work = _work_dir()
    tag = hashlib.sha1(str(deck).encode()).hexdigest()[:10]
    src, out = work / f"cs_{tag}{deck.suffix.lower()}", work / f"cs_{tag}.pdf"
    try:
        shutil.copyfile(deck, src)
        out.unlink(missing_ok=True)
        proc = subprocess.run(["osascript", "-e", script, str(src), str(out)], capture_output=True, text=True,
                              errors="replace", timeout=TIMEOUT + 600, stdin=subprocess.DEVNULL)
        if proc.returncode or not out.exists():
            raise RuntimeError((proc.stderr or proc.stdout).strip()[-300:] or f"{app} didn't write the PDF")
        shutil.move(out, pdf)
    finally:
        src.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def _mac_powerpoint(deck: Path, pdf: Path) -> None:
    _osascript(_MAC_POWERPOINT, "Microsoft PowerPoint", deck, pdf)


def _keynote(deck: Path, pdf: Path) -> None:
    _osascript(_KEYNOTE, "Keynote", deck, pdf)


MAC = sys.platform == "darwin"


def _converters():
    """In the order they're tried."""
    # Keynote first on a Mac: built in, fast, and never stops on a sandbox "grant access" prompt.
    return (_keynote, _mac_powerpoint, _libreoffice) if MAC else (_powerpoint, _libreoffice)


def soffice() -> Optional[str]:
    """LibreOffice's command-line program, if it's installed."""
    found = shutil.which("soffice")
    if found:
        return found
    if sys.platform == "darwin":
        return str(MAC_SOFFICE) if MAC_SOFFICE.exists() else None
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        exe = Path(root, "LibreOffice", "program", "soffice.exe") if root else None
        if exe and exe.exists():
            return str(exe)
    return None


def _libreoffice(deck: Path, pdf: Path) -> None:
    exe = soffice()
    if not exe:
        raise RuntimeError("LibreOffice isn't installed")
    proc = subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", str(pdf.parent), str(deck)],
                          capture_output=True, text=True, errors="replace", timeout=TIMEOUT,
                          stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    made = pdf.parent / (deck.stem + ".pdf")
    if proc.returncode or not made.exists():
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-300:] or "LibreOffice didn't write the PDF")
    made.replace(pdf)


def to_pdf(deck: Path, out_dir: Path) -> Path:
    """out_dir/<deck name>.pdf, made from the deck unless it's already there and newer."""
    pdf = out_dir / (deck.stem + ".pdf")
    if pdf.exists() and pdf.stat().st_mtime >= deck.stat().st_mtime:
        return pdf
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"  converting {deck.name} to PDF...")
    errors = []
    # Into a scratch folder first, so a failed conversion never leaves a half file to be reused.
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        part = Path(tmp, deck.stem + ".pdf")
        for convert in _converters():
            try:
                convert(deck.resolve(), part)
                part.replace(pdf)
                return pdf
            except Exception as e:  # noqa: BLE001 - try the next converter
                errors.append(f"{convert.__name__.strip('_')}: {e}")
    raise RuntimeError(f"Can't read {deck.name}: install PowerPoint, Keynote (Mac) or LibreOffice, or save it as PDF "
                       f"({'; '.join(errors)})")
