"""Finds the newest release on GitHub, downloads its installer and runs it.

The installer runs silently (a progress window, no questions), closes the app if
it is still open, and starts the new version when it's done (see the [Run]
entry in packaging/installer.iss). Settings and the API key live outside the
program folder, so they carry over.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import urllib.error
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


def parse_release(data: dict) -> Release:
    release = Release(data.get("tag_name", ""), data.get("html_url", REPO_URL + "/releases"))
    for asset in data.get("assets", []):
        name = asset.get("name", "")
        if name.startswith("CourseSummarizer-Setup-") and name.endswith(".exe"):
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
    """Starts the installer on its own, so it keeps going after the app quits."""
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     creationflags=flags, close_fds=True)


# -- Updating straight from master ------------------------------------------------------------------------
# Every push to master is built by .github/workflows/master.yml into the pre-release "master-latest", whose
# installer is named CourseSummarizer-Setup-<version>-<short commit>.exe. The app compares the commit it was
# built from (src/build_info.py) with that build's commit, through GitHub's public API (no token, nothing
# sent but the requests). A source checkout compares with master itself and updates with git.
API = "https://api.github.com/repos/Eliya88/course_summarizer"
MASTER_TAG = "master-latest"
BRANCH = "master"


@dataclass
class Change:
    sha: str
    title: str
    author: str
    date: str  # ISO 8601


@dataclass
class UpdateCheck:
    """What a check found. state:
    "available": `target` has `changes` the installed build lacks, and (installed app) its installer is up;
    "uptodate":  the installed build has `target` already;
    "local":     the installed build isn't on master's line (ahead of it, on a branch, or unknown to GitHub):
                 never offered an "update", which could be a step back;
    "nobuild":   master has no finished build to install yet (CI still running, or none)."""
    state: str
    changes: list[Change]
    target: str = ""
    release: Optional[Release] = None


def _api(path: str) -> Optional[dict]:
    """GET a GitHub API path; None when GitHub doesn't know it (404, or 422 for an unknown commit)."""
    req = urllib.request.Request(API + path, headers={**_HEADERS, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return None
        raise


def master_build() -> tuple[str, Optional[Release]]:
    """(commit, release) of the newest master build. The release is None until its installer is up and named
    for that commit; the commit is "" when there's no master-latest release at all."""
    data = _api(f"/releases/tags/{MASTER_TAG}")
    if not data:
        return "", None
    commit = data.get("target_commitish", "")
    release = parse_release(data)
    named_for_it = bool(commit) and release.installer_name.removesuffix(".exe").endswith("-" + commit[:7])
    return commit, release if release.installer_url and named_for_it else None


def decide(installed: str, target: str, comparison: Optional[dict], built: bool = True) -> UpdateCheck:
    """The update decision, from the installed commit, the commit an update would bring, GitHub's
    comparison of the two (GET /compare/<installed>...<target>; None when GitHub doesn't know the installed
    commit) and whether that target's installer is built."""
    if not installed:
        return UpdateCheck("local", [], target)
    if not target:
        return UpdateCheck("nobuild", [])
    if comparison is None:
        return UpdateCheck("local", [], target)
    status = comparison.get("status")
    if status == "identical":
        return UpdateCheck("uptodate", [], target)
    if status != "ahead":  # "behind" (installed is newer than master) or "diverged" (it's on another line)
        return UpdateCheck("local", [], target)
    if not built:
        return UpdateCheck("nobuild", [], target)
    commits = comparison.get("commits") or []
    # Merge commits only say "Merge pull request #n": list the commits they brought instead.
    picked = [c for c in commits if len(c.get("parents") or []) < 2] or commits
    return UpdateCheck("available", [_change(c) for c in reversed(picked)][:50], target)


def _change(c: dict) -> Change:
    """One commit of GitHub's compare answer, newest first in the list."""
    info = c.get("commit") or {}
    author = info.get("author") or {}
    return Change(c.get("sha", "")[:7], (info.get("message") or "").strip().partition("\n")[0],
                  author.get("name", ""), author.get("date", ""))


def check_for_update(installed: str, from_source: bool) -> UpdateCheck:
    """Looks on GitHub for something newer than `installed`. Raises when GitHub can't be reached."""
    if from_source:
        head = _api(f"/commits/{BRANCH}")
        target, release, built = (head or {}).get("sha", ""), None, True
    else:
        target, release = master_build()
        built = release is not None
    comparison = _api(f"/compare/{installed}...{target}") if installed and target else None
    result = decide(installed, target, comparison, built)
    result.release = release
    return result


def ago(iso: str, now: Optional[float] = None) -> str:
    """"3 hours ago" for an ISO 8601 time; "" when it can't be read."""
    import time
    from datetime import datetime
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return ""
    s = max(0, int((time.time() if now is None else now) - then))
    for size, unit in ((86400 * 365, "year"), (86400 * 30, "month"), (86400 * 7, "week"), (86400, "day"),
                       (3600, "hour"), (60, "minute")):
        if s >= size:
            n = s // size
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def mac_app_clone() -> bool:
    """True in the Mac app (Course Summarizer.app), whose launcher sets COURSE_SUMMARIZER_PYTHON: its
    checkout is the app's own clone in Application Support, not someone's working copy."""
    import os
    return bool(os.environ.get("COURSE_SUMMARIZER_PYTHON"))


def update_source(step: Callable[[str], None]) -> None:
    """A source checkout's "Update now": git pull --ff-only on master, then pip install -r requirements.txt.
    Raises with git's or pip's own words when a step fails; the checkout is left as git left it."""
    import sys
    from .build_info import git
    from .paths import REPO

    def check(proc: subprocess.CompletedProcess, what: str) -> None:
        if proc.returncode:
            raise RuntimeError(f"{what} failed: {(proc.stderr or proc.stdout).strip()[-400:]}")

    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != BRANCH:
        # The Mac app's own clone, on a branch whose work is all in master by now (a test build from a
        # feature branch that got merged), moves onto master. A working checkout is never switched:
        # a new branch with no commits yet is "in master" too.
        if not mac_app_clone():
            raise RuntimeError(f"This checkout is on branch {branch or '(none)'}. Switch to {BRANCH} to update it.")
        check(git("fetch", "origin", BRANCH, timeout=300), "git fetch")
        if git("merge-base", "--is-ancestor", "HEAD", f"origin/{BRANCH}").returncode:
            raise RuntimeError(f"This checkout is on branch {branch or '(none)'}. Switch to {BRANCH} to update it.")
        step(f"Moving from {branch} to {BRANCH}")
        check(git("checkout", "-B", BRANCH, f"origin/{BRANCH}"), "git checkout")
        check(git("branch", f"--set-upstream-to=origin/{BRANCH}"), "git branch")
    step("Pulling master from GitHub")
    check(git("pull", "--ff-only", "origin", BRANCH, timeout=300), "git pull")
    step("Updating the Python packages")
    check(subprocess.run([_python(sys.executable), "-m", "pip", "install", "--disable-pip-version-check", "-q",
                          "-r", str(REPO / "requirements.txt")], cwd=REPO, capture_output=True, text=True,
                         errors="replace", timeout=900, stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)), "pip install")


def _python(exe: str) -> str:
    """python.exe in place of pythonw.exe (Course Summarizer.bat starts the app with pythonw), for pip.
    The Mac app runs Python through a link inside its bundle; its launcher names the real venv's Python
    in COURSE_SUMMARIZER_PYTHON, which is where packages must go."""
    import os
    if os.environ.get("COURSE_SUMMARIZER_PYTHON"):
        return os.environ["COURSE_SUMMARIZER_PYTHON"]
    p = Path(exe)
    console = p.with_name("python.exe")
    return str(console) if p.name.lower() == "pythonw.exe" and console.exists() else exe


def restart_from_source(hidden: bool = False) -> None:
    """Starts the app again from the checkout, on its own, so it outlives this process. `hidden`: the Mac
    app comes back in the menu bar only (an automatic update while its window was closed)."""
    import os
    import sys
    from .paths import REPO
    if sys.platform == "darwin":
        bundle = Path(sys.executable).parents[2]
        if bundle.suffix == ".app":
            # Through LaunchServices, as at login: macOS shows the menu bar icon only for an app it
            # launched itself. The new copy waits for this one to quit, so there's never two icons.
            env_args = ["--env", "COURSE_SUMMARIZER_START_HIDDEN=1"] if hidden else []
            subprocess.Popen(["/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; shift; exec "$@"',
                              "restart", str(os.getpid()), "/usr/bin/open", "-n", *env_args, str(bundle)],
                             start_new_session=True, close_fds=True)
            return
        env = {**os.environ, "COURSE_SUMMARIZER_START_HIDDEN": "1" if hidden else ""}
        subprocess.Popen([sys.executable, str(REPO / "app.py")], cwd=REPO, env=env, start_new_session=True,
                         close_fds=True)
        return
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    from .paths import FROZEN
    if FROZEN:  # the installed exe (a language change in Settings): just the exe again
        subprocess.Popen([sys.executable], creationflags=flags, close_fds=True)
        return
    subprocess.Popen([sys.executable, str(REPO / "app.py")], cwd=REPO, creationflags=flags, close_fds=True)
