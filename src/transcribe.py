"""Transcribe a course's lecture recordings on a Slurm GPU cluster (the app's Transcribe page).

Finds every .mp4 (or, with no video, .m4a or .mp3) under the chosen folder with no .srt of the same
name beside it, makes an mp3 of it if missing (ffmpeg), runs the Hebrew Whisper GPU job on the cluster
(submit.sh from the app's cluster/ folder, which "Set up cluster" copies there) and brings back the .srt,
next to the video, and the .txt, into the Transcripts folder beside it, where main.py picks it up.

Which cluster, and how to reach it, is set in the app's Settings and saved in its local settings
file (src/settings.py), never in the repo.

The VPN drops now and then, so every step can pick up where it stopped: each lecture has a fixed name
on the cluster, the job runs detached from the connection, and a lecture's next step is read off the
cluster's files. A lost connection is retried for a while; after that, Run again resumes.
"""
from __future__ import annotations

import hashlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Callable

from . import settings
from .config import _TRANSCRIPT_DIR_NAMES, _natural_key
from .paths import resource

# Fail instead of waiting on a password prompt nobody sees, or on a VPN that's down.
SSH = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
       # and drop a link that went dead mid-transfer within a minute, so the retry below takes over
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
PARALLEL = 3  # lectures in flight at once; each holds one GPU job while it runs
POLL = 30  # seconds between checks on a running job
RETRY, GIVE_UP = 30, 30 * 60  # seconds between tries while the connection is down, and how long to keep trying
# How far a lecture got on the cluster, as its first line: done | failed (then the
# log's end) | running (then submit.sh's last line, then the GPU and progress once the job has started) |
# stale (submit.sh died with no exit code: no job after 10 min, or its job ended 10 min ago; then the log's end) |
# uploaded | partial <bytes uploaded> | missing (no submit.sh in the cluster folder).
# The job writes its .srt/.txt as it goes, so only submit.sh's exit code says they're whole.
# {dir} and {audio} are Cluster.sh() paths.
STATE = """s={stem}; cd {dir} 2>/dev/null && [ -f submit.sh ] || {{ echo missing; exit 0; }}
j=$(grep -o 'job [0-9]*' logs/$s.submit 2>/dev/null | tail -n 1 | cut -d' ' -f2)
gpu=$(grep -m 1 -o 'NVIDIA[^,]*' logs/whisper_he_$j.out 2>/dev/null)  # the job logs it as it starts
if [ -f logs/$s.rc ]; then
  if [ "$(cat logs/$s.rc)" = 0 ] && [ -f output/$s.srt ] && [ -f output/$s.txt ]; then
    echo done; echo "$gpu"  # the GPU, then the job's run time
    echo "$(sacct -j "$j" -X -n -o Elapsed 2>/dev/null | xargs)"
  else echo failed; tail -n 5 logs/$s.submit; fi
elif [ -f logs/$s.submit ] && find logs/$s.submit -mmin +10 | grep -q . && {{ [ -z "$j" ] ||
     sacct -j "$j" -X -n -o State 2>/dev/null | grep -qE 'COMPLETED|FAILED|CANCELLED|TIMEOUT|OUT_OF_ME|NODE_FAIL|PREEMPTED|BOOT_FAIL|DEADLINE'; }}
then echo stale; tail -n 5 logs/$s.submit
elif [ -f logs/$s.submit ]; then echo running; tail -n 1 logs/$s.submit; echo "$gpu"
  # The audio's length in minutes, then how far the job got, as hh:mm:ss.
  grep -o 'audio duration: [0-9.]*' logs/whisper_he_$j.out 2>/dev/null | cut -d' ' -f3
  grep -o '^\\[[0-9:]*' logs/whisper_he_$j.out 2>/dev/null | tail -n 1 | tr -d '['
elif [ -f {audio}/$s.mp3 ]; then echo uploaded
else echo partial $(stat -c %s {audio}/$s.mp3.part 2>/dev/null || echo 0); fi"""
# Starts submit.sh detached, so a dropped connection doesn't kill it. It asks for
# the preferred GPU type, switches to the fallback one if that doesn't start
# within a minute, and waits for the job; its exit code lands in logs/<stem>.rc.
# {env} is Cluster.job_env(): the job settings submit.sh reads.
START = r"""s={stem}; a={audio}; cd {dir}; mv -f $a/$s.mp3.part $a/$s.mp3 2>/dev/null
{env}
mkdir -p logs; rm -f logs/$s.rc; : > logs/$s.submit
setsid nohup bash -c "bash submit.sh $a/$s.mp3 > logs/$s.submit 2>&1; echo \$? > logs/$s.rc.tmp; mv logs/$s.rc.tmp logs/$s.rc" \
  > /dev/null 2>&1 < /dev/null &"""
# Where each step starts on its lecture's share of the bar.
STEPS = {"Converting to mp3": 0.0, "Uploading": 0.1, "Waiting for a GPU": 0.25, "Transcribing on the GPU": 0.3,
         "Downloading": 0.95}


class Stopped(Exception):
    pass


_NAME = re.compile(r"[A-Za-z0-9._-]*")
_PATH = re.compile(r"[A-Za-z0-9._/-]*")


@dataclass
class Cluster:
    """Where the cluster is and how jobs run there: the Cluster settings, saved
    locally under "cluster" in the app's settings, never in the repo."""
    host: str = ""  # an ssh host name, or an alias from ~/.ssh/config (which can also set the port and key)
    user: str = ""  # optional when the alias names it
    key: str = ""  # private key file, optional when the alias or ssh-agent has it
    folder: str = "transcription"  # where cluster/ was copied, relative to the home folder or absolute
    audio: str = "audio"  # where uploaded recordings go, likewise
    partition: str = ""  # Slurm partition; empty for the cluster's default
    prefer_gpu: str = ""  # Slurm GPU type to ask for first, e.g. rtx_3090; empty for any GPU
    fallback_gpu: str = ""  # GPU type to take instead if the first doesn't start within a minute
    exclude: str = ""  # nodes to avoid, comma-separated
    env: str = ""  # the conda env setup.sh made; empty for ~/.conda/envs/whisper

    @classmethod
    def load(cls) -> "Cluster":
        saved = settings.get("cluster") or {}
        return cls(**{f.name: str(saved[f.name]).strip() for f in fields(cls) if f.name in saved})

    def save(self) -> None:
        settings.save(cluster=asdict(self))

    def problems(self) -> list[str]:
        """What's missing or unusable, as sentences for the user; empty when it can be used."""
        out = []
        if not self.host:
            out.append("Enter the cluster's host name or ssh alias.")
        for label, value, pattern in (("Host", self.host, _NAME), ("User", self.user, _NAME),
                                      ("Partition", self.partition, _NAME),
                                      ("Preferred GPU", self.prefer_gpu, _NAME),
                                      ("Fallback GPU", self.fallback_gpu, _NAME),
                                      ("Excluded nodes", self.exclude, re.compile(r"[A-Za-z0-9._,\[\]-]*")),
                                      ("Cluster folder", self.folder, _PATH), ("Audio folder", self.audio, _PATH),
                                      ("Conda env", self.env, _PATH)):
            if not pattern.fullmatch(value) or value.startswith("-"):
                out.append(f"{label} can only have letters, digits and . _ - characters"
                           + (" and /" if pattern is _PATH else "") + f": {value!r}")
        if not self.folder or not self.audio:
            out.append("Enter the cluster folder and the audio folder.")
        if self.key and not Path(self.key).is_file():
            out.append(f"No key file at {self.key}")
        return out

    def target(self) -> str:
        return f"{self.user}@{self.host}" if self.user else self.host

    def ssh_options(self) -> list[str]:
        return SSH + (["-i", self.key] if self.key else [])

    @staticmethod
    def sh(path: str) -> str:
        """`path` for a cluster shell command: relative ones are under the home folder."""
        return shlex.quote(path) if path.startswith("/") else '"$HOME"/' + shlex.quote(path)

    def job_env(self) -> str:
        """The job settings submit.sh reads, as an export line."""
        env = {"PARTITION": self.partition, "PREFER_GPU": self.prefer_gpu, "FALLBACK_GPU": self.fallback_gpu,
               "EXCLUDE": self.exclude}
        line = "export " + " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())
        return line + (f" WHISPER_ENV={self.sh(self.env)}" if self.env else "")

    def state_script(self, stem: str) -> str:
        return STATE.format(stem=stem, dir=self.sh(self.folder), audio=self.sh(self.audio))

    def start_script(self, stem: str) -> str:
        return START.format(stem=stem, dir=self.sh(self.folder), audio=self.sh(self.audio), env=self.job_env())

    def setup_script(self, step: str) -> str:
        """The cluster command for one step of "Set up cluster": prepare, start or poll."""
        env = f"export WHISPER_ENV={self.sh(self.env)}; " if self.env else ""
        return SETUP[step].format(dir=self.sh(self.folder), env=env)


# The code that runs on the cluster, which "Set up cluster" uploads into the cluster folder.
CLUSTER_CODE = resource("cluster")
CLUSTER_FILES = ("submit.sh", "transcribe.sbatch", "transcribe.py", "setup.sh")
# "Set up cluster" steps. setup.sh runs detached (like the jobs), so a dropped VPN or a closed
# window doesn't stop the ~3 GB model download; the window just watches its log.
# `[s]etup` keeps pgrep from matching the command that runs pgrep.
# "Is setup.sh running?" is read off a heartbeat file the setup touches every 20 s, not pgrep:
# a cluster address can hand each connection to a different login node (many university clusters do),
# and pgrep only sees the node it runs on, while the home folder is shared by all of them.
# Run from the cluster folder.
# No braces here: the SETUP scripts below go through str.format().
_RUNNING = "[ ! -f logs/setup.rc ] && find logs/setup.alive -mmin -2 2>/dev/null | grep -q ."
SETUP = {
    # make the folder; say so if a setup is already running there, so the files aren't replaced under it
    "prepare": "mkdir -p {dir}/logs {dir}/.incoming && cd {dir} && if " + _RUNNING + "; then echo running; else echo ready; fi",
    # The files go to .incoming/ first and are renamed into place: overwriting submit.sh in place
    # would break a lecture's submit.sh that is running now, since bash reads a script as it goes.
    # bash -l: a login shell, so the cluster's profile puts conda (or `module`) on PATH
    "start": r"""cd {dir} || exit 1
mv -f .incoming/* . && rmdir .incoming || exit 1
rm -f logs/setup.rc
touch logs/setup.alive
{env}setsid nohup bash -c "(while [ ! -f logs/setup.rc ] && kill -0 \$\$ 2>/dev/null; do touch logs/setup.alive; sleep 20; done) & bash -l setup.sh > logs/setup.log 2>&1; echo \$? > logs/setup.rc" > /dev/null 2>&1 < /dev/null &
echo started""",
    # first line: setup.sh's exit code, or "-" while it runs (or "lost" if it died without one);
    # then the log's last lines, with download progress bars (\r) split into lines
    "poll": r"""cd {dir} || exit 1
if [ -f logs/setup.rc ]; then cat logs/setup.rc; elif """ + _RUNNING + r"""; then echo -; else echo lost; fi
tr '\r' '\n' < logs/setup.log 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 4""",
}
SETUP_POLL = 5  # seconds between looks at the setup's log


SOURCES = (".mp4", ".m4a", ".mp3")  # a lecture with several of these is listed by the first


def pending(folder: Path) -> list[Path]:
    """Recordings under `folder` with no .srt of the same name beside them, one per lecture."""
    return sorted((p for p in folder.rglob("*.*")
                   if p.suffix.lower() in SOURCES and not p.stem.endswith(".part")  # a half-made mp3
                   and not p.with_suffix(".srt").exists()
                   and not any(p.with_suffix(s).exists() for s in SOURCES[:SOURCES.index(p.suffix.lower())])),
                  key=lambda p: _natural_key(str(p)))


def transcripts_dir(video: Path) -> Path:
    """The video folder's Transcripts subfolder (any name main.py accepts), made if missing."""
    found = next((d for d in video.parent.iterdir() if d.is_dir() and d.name.lower() in _TRANSCRIPT_DIR_NAMES),
                 None)
    if found:
        return found
    (d := video.parent / "Transcripts").mkdir(exist_ok=True)
    return d


RECORDING_DIR_NAMES = {"recordings", "recording", "הקלטות", "הקלטה"}  # matched in any case


def ensure_transcripts(course: Path) -> Path:
    """The course's Recordings/Transcripts folder (any accepted spelling of either), made if missing."""
    recordings = next((d for d in sorted(course.iterdir()) if d.is_dir() and d.name.lower() in RECORDING_DIR_NAMES),
                      course / "Recordings")
    recordings.mkdir(exist_ok=True)
    return transcripts_dir(recordings / "_")


def remote_stem(video: Path) -> str:
    """The lecture's name on the cluster: named after the video (path and size), so a later run finds it there.
    Shell-safe ASCII, so a name like "lecture 4.1" or a Hebrew one works in the cluster commands."""
    tag = hashlib.sha1(f"{video.resolve()}|{video.stat().st_size}".encode()).hexdigest()[:10]
    return f"{re.sub(r'[^A-Za-z0-9._-]', '_', video.stem)}_{tag}"


def ffmpeg_exe() -> str:
    """The ffmpeg that ships with the app (imageio-ffmpeg), else the one on PATH."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - not installed, or its binary is missing
        return shutil.which("ffmpeg") or "ffmpeg"


def missing_tools() -> list[str]:
    """What this computer lacks to transcribe, as sentences for the user."""
    out = []
    if not shutil.which("ssh"):
        out.append("Windows' OpenSSH client isn't installed: Settings > System > Optional features > "
                   "add \"OpenSSH Client\"." if sys.platform == "win32" else "ssh isn't installed.")
    exe = ffmpeg_exe()
    if not (Path(exe).is_file() or shutil.which(exe)):
        out.append("ffmpeg wasn't found.")
    return out


def progress(minutes: str, at: str) -> float:
    """How far the job got: `at` (the log's last timestamp, hh:mm:ss or mm:ss) over the audio's `minutes`.
    0 for anything it can't read, so an odd log line never fails a running lecture."""
    try:
        return sum(float(x) * 60 ** k for k, x in enumerate(reversed(at.split(":")))) / 60 / float(minutes)
    except (ValueError, ZeroDivisionError):
        return 0.0


class TranscribeRun:
    """One Run: transcribes `videos` on `cluster`, PARALLEL at a time, in the thread that calls run().
    Each lecture's progress goes to report(row, status, fraction), fraction None for "unchanged";
    it's called from worker threads. Lectures that failed are in .errors (path -> message) afterwards."""

    def __init__(self, videos: list[Path], cluster: "Cluster",
                 report: Callable[[int, str, float | None], None]) -> None:
        self.videos, self.cluster, self.report = videos, cluster, report
        self.lock = threading.Lock()
        self.procs: set[subprocess.Popen] = set()
        self.stop_event = threading.Event()
        self.current: dict[int, str] = {}
        self.errors: dict[str, str] = {}

    def run(self) -> None:
        with ThreadPoolExecutor(PARALLEL) as pool:
            list(pool.map(self._transcribe, range(len(self.videos))))

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

    def _transcribe(self, i: int) -> None:
        video = self.videos[i]
        try:
            mp3 = video.with_suffix(".mp3")
            if not mp3.exists():
                self._step(i, "Converting to mp3")
                part = mp3.with_name(mp3.stem + ".part.mp3")  # a stopped run leaves no half mp3 behind
                try:
                    self._run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video),
                               "-vn", "-ac", "1", "-b:a", "64k", str(part)])
                    part.replace(mp3)
                finally:
                    part.unlink(missing_ok=True)
            stem = remote_stem(video)
            state, detail = self._state(i, stem)
            if state.startswith("partial"):
                self._step(i, "Uploading")
                have, size = int(state.split()[1]), mp3.stat().st_size
                if have != size:
                    # From an ASCII-named copy: sftp's batch parsing and globbing never see the real name
                    # (Hebrew, spaces, "&", "[ ]"). reput carries on a half-uploaded file; put starts over.
                    with tempfile.TemporaryDirectory() as tmp:
                        shutil.copyfile(mp3, Path(tmp, stem + ".mp3"))
                        audio = self.cluster.audio
                        batch = f"-mkdir {audio}\n{'reput' if 0 < have < size else 'put'} {stem}.mp3 {audio}/{stem}.mp3.part\n"
                        self._remote(i, ["sftp", *self.cluster.ssh_options(), "-b", "-", self.cluster.target()],
                                     batch, cwd=Path(tmp))
                    state, detail = self._state(i, stem)
                    if state.startswith("partial") and (have := int(state.split()[1])) != size:
                        # START would make a short file the lecture's audio
                        raise RuntimeError(f"Upload incomplete: {have} of {size} bytes reached the cluster. "
                                           "Press Run to resume.")
            started = False
            while state != "done":
                if started and state != "running":
                    if state == "failed":
                        raise RuntimeError(detail or f"The job failed. See {self.cluster.folder}/logs/ on the cluster.")
                    raise RuntimeError("submit.sh stopped without an exit code:\n" + detail if state == "stale"
                                       else f"The job didn't start (the cluster says: {state}).")
                if state != "running":  # not started yet, or failed or died on an earlier run
                    self._remote(i, ["ssh", *self.cluster.ssh_options(), self.cluster.target(),
                                     self.cluster.start_script(stem)])
                    started = True
                    state, detail = self._state(i, stem)  # not the old run's log as this one's progress
                    continue
                _, gpu, minutes, at = (detail.split("\n") + [""] * 3)[:4]
                gpu = gpu.strip().replace("NVIDIA GeForce ", "")
                step = ("Transcribing on the GPU" if "RUNNING" in detail else "Waiting for a GPU") \
                    + (f" ({gpu})" if gpu else "")
                self._step(i, step, progress(minutes, at.strip()))
                self._wait(POLL)
                state, detail = self._state(i, stem)
            gpu, _, took = detail.partition("\n")
            done = ["Done", *filter(None, (gpu.replace("NVIDIA GeForce ", ""), took.strip().removeprefix("00:")))]
            self._step(i, "Downloading")
            with tempfile.TemporaryDirectory() as tmp:
                # The two whole files by name, never a glob that could catch a job's .part files.
                remote = f"{self.cluster.target()}:{self.cluster.folder}/output/{stem}"
                self._remote(i, ["scp", *self.cluster.ssh_options(), f"{remote}.srt", f"{remote}.txt", tmp])
                txt = transcripts_dir(video) / f"{video.stem}.txt"
                if txt.exists():  # keep a transcript that's already there (maybe from another tool)
                    done.append("kept the existing .txt")
                else:
                    shutil.move(Path(tmp, stem + ".txt"), txt)
                shutil.move(Path(tmp, stem + ".srt"), video.with_suffix(".srt"))  # last: marks the lecture done
            self.report(i, "  ·  ".join(done), 1.0)
        except Stopped:
            self.report(i, "Stopped", None)
        except Exception as e:  # one lecture failing shouldn't stop the others
            self.errors[str(video)] = str(e)
            self.report(i, "Failed", None)

    def _step(self, i: int, step: str, done: float = 0.0) -> None:
        """`done`: how much of the step is behind it, moving the bar toward the next step."""
        self.current[i] = step
        start = STEPS[step.split(" (")[0]]  # "Transcribing on the GPU (RTX 3090)"
        end = min((v for v in STEPS.values() if v > start), default=1.0)
        self.report(i, step, start + (end - start) * min(done, 1.0))

    def _state(self, i: int, stem: str) -> tuple[str, str]:
        out = self._remote(i, ["ssh", *self.cluster.ssh_options(), self.cluster.target(),
                               self.cluster.state_script(stem)])
        state, _, detail = out.strip().partition("\n")
        if state == "missing":
            raise RuntimeError(f"No submit.sh in {self.cluster.folder} on the cluster. Press Set up cluster in "
                               "Settings, or fix the cluster folder there.")
        return state, detail.strip()

    def _wait(self, seconds: float) -> None:
        if self.stop_event.wait(seconds):
            raise Stopped

    def _remote(self, i: int, cmd: list[str], stdin: str | None = None, cwd: Path | None = None) -> str:
        """`_run` for a command that talks to the cluster: retried while the connection is down."""
        failing_since = None
        while True:
            try:
                out = self._run(cmd, stdin, cwd)
                if failing_since is not None and i in self.current:
                    self._step(i, self.current[i])  # back from "Connection lost"
                return out
            except RuntimeError as e:
                failing_since = failing_since or time.monotonic()
                if time.monotonic() - failing_since > GIVE_UP:
                    raise RuntimeError(f"No connection to the cluster for {GIVE_UP // 60} min "
                                       f"(press Run to resume):\n{e}") from None
                self.report(i, "Connection lost, retrying", None)
                self._wait(RETRY)

    def _run(self, cmd: list[str], stdin: str | None = None, cwd: Path | None = None) -> str:
        with self.lock:
            if self.stop_event.is_set():
                raise Stopped
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd,
                                    encoding="utf-8", errors="replace",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.procs.add(proc)
        out = proc.communicate(stdin)[0]
        with self.lock:
            self.procs.discard(proc)
        if self.stop_event.is_set():
            raise Stopped
        if proc.returncode:
            raise RuntimeError(out.strip()[-600:] or f"{cmd[0]} exited with code {proc.returncode}")
        return out

    def stop(self) -> None:
        with self.lock:
            self.stop_event.set()
            for proc in self.procs:
                proc.kill()


# (label, Cluster field, hint, optional), in the Settings page's cluster section.
CONNECTION = [
    ("Host", "host", "The login address, or a Host alias from your ~/.ssh/config", False),
    ("User", "user", "Your username on the cluster, unless the alias sets it", True),
    ("Key file", "key", "Your private key, if ssh doesn't find it by itself", True),
    ("Cluster folder", "folder", "Where Set up cluster puts the code; relative to your home folder", False),
    ("Audio folder", "audio", "Where recordings are uploaded; relative to your home folder", False),
]
JOBS = [
    ("Partition", "partition", "Empty uses the cluster's default; sinfo -s lists them", True),
    ("Preferred GPU", "prefer_gpu", "A Slurm GPU type, e.g. rtx_3090; empty takes any GPU", True),
    ("Fallback GPU", "fallback_gpu", "Used if the preferred one isn't free within a minute", True),
    ("Excluded nodes", "exclude", "Comma-separated, e.g. nodes that kill jobs at once", True),
    ("Conda env", "env", "Empty for ~/.conda/envs/whisper", True),
]



def _ssh(cluster: Cluster, script: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", *cluster.ssh_options(), cluster.target(), script], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _failed(proc: subprocess.CompletedProcess) -> str:
    return (proc.stderr or proc.stdout).strip()[-300:] or f"exit code {proc.returncode}"


def set_up_cluster(cluster: Cluster, status, closed) -> tuple[bool, str]:
    """Upload cluster/ into the cluster folder and run setup.sh there, reporting its log's
    last line through status(text) until it ends or closed() says the window went away."""
    proc = _ssh(cluster, cluster.setup_script("prepare"))
    if proc.returncode:
        return False, "Couldn't connect: " + _failed(proc)
    if proc.stdout.split()[-1:] != ["running"]:
        status("Uploading the cluster code…")
        with tempfile.TemporaryDirectory() as tmp:
            # LF line endings whatever the checkout has, or bash on the cluster chokes on the \r
            files = []
            for name in CLUSTER_FILES:
                (copy := Path(tmp) / name).write_bytes((CLUSTER_CODE / name).read_bytes().replace(b"\r\n", b"\n"))
                files.append(str(copy))
            proc = subprocess.run(["scp", "-q", *cluster.ssh_options(), *files, f"{cluster.target()}:{cluster.folder}/.incoming/"],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                                  stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            return False, "Upload failed: " + _failed(proc)
        proc = _ssh(cluster, cluster.setup_script("start"))
        if proc.returncode or "started" not in proc.stdout:
            return False, "Couldn't start setup.sh: " + _failed(proc)
    status("Setting up: starting…")
    lost_since = None
    while not closed():
        time.sleep(SETUP_POLL)
        try:
            proc = _ssh(cluster, cluster.setup_script("poll"))
        except subprocess.TimeoutExpired:
            proc = None
        if proc is None or proc.returncode:
            lost_since = lost_since or time.time()
            if time.time() - lost_since > GIVE_UP:
                return False, "Lost the connection. The setup goes on on the cluster: press Set up cluster again to watch it."
            status("Connection lost; setup goes on on the cluster. Retrying…")
            continue
        lost_since = None
        lines = proc.stdout.strip().splitlines() or ["-"]
        code, log = lines[0].strip(), lines[1:]
        if code == "-":
            status("Setting up: " + (log[-1][:90] if log else "starting…"))
        elif code == "0":
            ok, msg = check_cluster(cluster)
            return ok, "Setup finished. " + msg
        else:
            why = "\n".join(line[:120] for line in log[-3:])
            return False, (f"setup.sh failed (see {cluster.folder}/logs/setup.log):\n{why}" if code != "lost" else
                           f"setup.sh stopped without finishing (see {cluster.folder}/logs/setup.log):\n{why}")
    return False, "Closed."


def check_cluster(cluster: Cluster) -> tuple[bool, str]:
    """(ok, message): can the cluster be reached, and is the cluster folder set up there?"""
    answer, message = cluster_status(cluster)
    return answer == "ok", message


def cluster_status(cluster: Cluster) -> tuple[str, str]:
    """(answer, message), the answer one of ok, nofolder, noscripts, noslurm, settingup, nomodel, offline or
    unexpected. It only looks: nothing on the cluster changes."""
    folder = cluster.sh(cluster.folder)
    script = (f"cd {folder} 2>/dev/null || {{ echo nofolder; exit 0; }}; "
              "[ -f submit.sh ] && [ -f transcribe.sbatch ] && [ -f transcribe.py ] || { echo noscripts; exit 0; }; "
              "command -v sbatch > /dev/null || { echo noslurm; exit 0; }; "
              # setup.sh still going (heartbeat), or not run through yet: no env or no model
              + _RUNNING + " && { echo settingup; exit 0; }; "
              + f"[ -x {cluster.sh(cluster.env) if cluster.env else '\"$HOME\"/.conda/envs/whisper'}/bin/python ] "
              "&& [ -f models/ivrit-large-v3/model.bin ] || { echo nomodel; exit 0; }; echo ok")
    try:
        proc = _ssh(cluster, script)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "offline", f"Couldn't connect: {e}"
    if proc.returncode:
        return "offline", "Couldn't connect: " + _failed(proc)
    answer = (proc.stdout.strip().splitlines()[-1:] or [""])[0]
    message = {
        "ok": "Connected. The cluster folder is set up.",
        "nofolder": f"Connected, but there's no {cluster.folder} folder yet. Press Set up cluster.",
        "noscripts": f"Connected, but {cluster.folder} is missing submit.sh, transcribe.sbatch or "
                     "transcribe.py. Press Set up cluster.",
        "noslurm": "Connected, but sbatch isn't found there: is this a Slurm login node?",
        "settingup": "Connected. Set up cluster is still running there (the model download takes "
                     "10-30 min); check again in a few minutes.",
        "nomodel": "Connected, but the Whisper env or model isn't there yet. Press Set up cluster.",
    }.get(answer)
    return (answer, message) if message else ("unexpected", f"Unexpected answer: {proc.stdout.strip()[-300:]}")
