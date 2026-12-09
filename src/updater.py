"""Finds the newest release on GitHub, downloads its installer and runs it.

On a Mac the "installer" is the release's .dmg: it is opened in Finder and the
user drags the app onto Applications. On Windows the installer runs silently (a progress window, no questions), closes the app if
it is still open, and starts the new version when it's done (see the [Run]
entry in packaging/installer.iss). Settings and the API key live outside the
program folder, so they carry over.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

REPO_URL = "https://github.com/Eliya88/course_summarizer"
RELEASES_API = "https://api.github.com/repos/Eliya88/course_summarizer/releases/latest"
_HEADERS = {"User-Agent": "course-summarizer"}


@dataclass
class Release:
    tag: str
    page: str
    installer_url: str = ""
    installer_name: str = ""
    size: int = 0
    sha256: str = ""

    @property
    def version(self) -> str:
        return self.tag.lstrip("vV")


def version_tuple(tag: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in tag.lstrip("vV").split("."))
    except ValueError:
        return ()


def _is_installer(name: str, platform: str) -> bool:
    """CourseSummarizer-Setup-X.Y.Z.exe for Windows, CourseSummarizer-X.Y.Z-mac.dmg for a Mac."""
    if platform == "darwin":
        return name.startswith("CourseSummarizer-") and name.endswith("-mac.dmg")
    return name.startswith("CourseSummarizer-Setup-") and name.endswith(".exe")


def parse_release(data: dict, platform: str = sys.platform) -> Release:
    release = Release(data.get("tag_name", ""), data.get("html_url", REPO_URL + "/releases"))
    for asset in data.get("assets", []):
        name = asset.get("name", "")
        if _is_installer(name, platform):
            digest = asset.get("digest") or ""
            release.installer_url = asset.get("browser_download_url", "")
            release.installer_name = name
            release.size = int(asset.get("size") or 0)
            release.sha256 = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            break
    return release


def latest_release() -> Release:
    """The newest release on GitHub. Sends nothing but the request."""
    req = urllib.request.Request(RELEASES_API, headers={**_HEADERS, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return parse_release(json.load(r))


def download_installer(release: Release, progress: Optional[Callable[[int, int], None]] = None,
                       cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Downloads the installer into the temp folder and checks its size and
    SHA-256 against what GitHub lists. Returns its path; raises on any mismatch."""
    if not release.installer_url:
        raise RuntimeError("This release has no installer to download.")
    folder = Path(tempfile.gettempdir()) / "CourseSummarizer-update"
    folder.mkdir(exist_ok=True)
    path = folder / release.installer_name
    part = path.with_suffix(".part")
    sha, done = hashlib.sha256(), 0
    req = urllib.request.Request(release.installer_url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
        total = release.size or int(r.headers.get("Content-Length") or 0)
        while chunk := r.read(1 << 16):
            if cancelled():
                raise RuntimeError("Download stopped.")
            f.write(chunk)
            sha.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if release.size and done != release.size:
        part.unlink(missing_ok=True)
        raise RuntimeError("The download was incomplete. Try again.")
    if release.sha256 and sha.hexdigest() != release.sha256.lower():
        part.unlink(missing_ok=True)
        raise RuntimeError("The download doesn't match the release's checksum. Try again.")
    os.replace(part, path)
    return path


def run_installer(path: Path) -> None:
    """Starts the installer on its own, so it keeps going after the app quits.
    On a Mac it opens the downloaded .dmg in Finder."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)], close_fds=True)
        return
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     creationflags=flags, close_fds=True)
