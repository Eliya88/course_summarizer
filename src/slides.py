"""Turns PowerPoint lectures (.pptx, .ppt) into PDFs the pipeline can read: with PowerPoint when it's
installed, else LibreOffice. Each deck is converted once; the PDF is reused until the deck changes."""
from __future__ import annotations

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
        # PowerPoint is driven through Windows' COM; on a Mac only LibreOffice can do it.
        for convert in ((_libreoffice,) if sys.platform == "darwin" else (_powerpoint, _libreoffice)):
            try:
                convert(deck.resolve(), part)
                part.replace(pdf)
                return pdf
            except Exception as e:  # noqa: BLE001 - try the next converter
                errors.append(f"{convert.__name__.strip('_')}: {e}")
    needs = "LibreOffice" if sys.platform == "darwin" else "PowerPoint or LibreOffice"
    raise RuntimeError(f"Can't read {deck.name}: install {needs}, or save it as PDF "
                       f"({'; '.join(errors)})")
