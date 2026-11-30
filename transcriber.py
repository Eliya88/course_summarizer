"""The app's Transcription tab: transcribe a course's lecture recordings on a Slurm GPU cluster.

Finds every .mp4 (or, with no video, .m4a or .mp3) under the
chosen folder with no .srt of the same name beside it, makes an mp3 of it if missing (ffmpeg), runs the Hebrew Whisper GPU job on the cluster
(submit.sh from this repo's cluster/ folder, copied there) and brings back the .srt, next to the
video, and the .txt, into the Transcripts folder beside it, where main.py
picks it up.

Which cluster, and how to reach it, is set in the tab's Cluster settings and
saved in the app's local settings file (output/, which git ignores).

The VPN drops now and then, so every step can pick up where it stopped: each
lecture has a fixed name on the cluster, the job runs detached from the
connection, and a lecture's next step is read off the cluster's files. A lost
connection is retried for a while; after that, Run again resumes.

Open it from "Course Summarizer.bat" or `python app.py`.
"""
from __future__ import annotations

import hashlib
import os
import queue
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app import (ACCENT, BG, BORDER, CARD, FONT, GREEN, MUTED, RED, SETTINGS, TEXT, Page, _card, _load_settings,
                 _save_settings)
from src.config import _TRANSCRIPT_DIR_NAMES, _natural_key

# Fail instead of waiting on a password prompt nobody sees, or on a VPN that's down.
SSH = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
       # and drop a link that went dead mid-transfer within a minute, so the retry below takes over
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
PARALLEL = 3  # lectures in flight at once; each holds one GPU job while it runs
POLL = 30  # seconds between checks on a running job
RETRY, GIVE_UP = 30, 30 * 60  # seconds between tries while the connection is down, and how long to keep trying
WARN_EVERY = 3 * 60  # seconds between "connection lost" popups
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
        saved = _load_settings(SETTINGS).get("cluster") or {}
        return cls(**{f.name: str(saved[f.name]).strip() for f in fields(cls) if f.name in saved})

    def save(self) -> None:
        _save_settings(cluster=asdict(self))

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
CLUSTER_CODE = Path(__file__).resolve().parent / "cluster"
CLUSTER_FILES = ("submit.sh", "transcribe.sbatch", "transcribe.py", "setup.sh")
# "Set up cluster" steps. setup.sh runs detached (like the jobs), so a dropped VPN or a closed
# window doesn't stop the ~3 GB model download; the window just watches its log.
# `[s]etup` keeps pgrep from matching the command that runs pgrep.
_RUNNING = "pgrep -u \"$(id -u)\" -f 'bash -l [s]etup.sh' > /dev/null"
SETUP = {
    # make the folder; say so if a setup is already running there, so the files aren't replaced under it
    "prepare": "mkdir -p {dir}/logs {dir}/.incoming && cd {dir} && if " + _RUNNING + "; then echo running; else echo ready; fi",
    # The files go to .incoming/ first and are renamed into place: overwriting submit.sh in place
    # would break a lecture's submit.sh that is running now, since bash reads a script as it goes.
    # bash -l: a login shell, so the cluster's profile puts conda (or `module`) on PATH
    "start": r"""cd {dir} || exit 1
mv -f .incoming/* . && rmdir .incoming || exit 1
rm -f logs/setup.rc
{env}setsid nohup bash -c "bash -l setup.sh > logs/setup.log 2>&1; echo \$? > logs/setup.rc" > /dev/null 2>&1 < /dev/null &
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


def progress(minutes: str, at: str) -> float:
    """How far the job got: `at` (the log's last timestamp, hh:mm:ss or mm:ss) over the audio's `minutes`.
    0 for anything it can't read, so an odd log line never fails a running lecture."""
    try:
        return sum(float(x) * 60 ** k for k, x in enumerate(reversed(at.split(":")))) / 60 / float(minutes)
    except (ValueError, ZeroDivisionError):
        return 0.0


class TranscriberPage(Page):
    def __init__(self, window) -> None:
        super().__init__(window, "Transcribe every lecture recording (L1.mp4, L2.m4a, L3.mp3, …) "
                                 "that has no subtitles yet.")
        px = float(self.tk.call("tk", "scaling"))
        s = ttk.Style(self)
        s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                    bordercolor=BORDER, rowheight=int(px * 18))
        s.configure("Treeview.Heading", background=BG, foreground=MUTED, font=(FONT, 8, "bold"), relief="flat")
        s.map("Treeview", background=[("selected", BG)], foreground=[("selected", TEXT)])

        self.events: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.procs: set[subprocess.Popen] = set()
        self.running = False
        self.stop_event = threading.Event()
        self.videos: list[Path] = []
        self.course = tk.StringVar(value=_load_settings(SETTINGS).get("transcribe_course", ""))

        # A course in the shared base folder, picked from the list; a new base folder clears it.
        source = _card(self, "Source")
        self.base.trace_add("write", lambda *_: (self.course.set(""), self._scan()))
        ttk.Label(source, text="COURSE NAME", style="Field.TLabel").pack(anchor="w")
        row = ttk.Frame(source)
        row.pack(fill="x", pady=(2, 0))
        prefix = ttk.Label(row, style="Muted.TLabel")
        prefix.pack(side="left")
        self.base.trace_add("write", lambda *_: prefix.configure(text=self._prefix()))
        prefix.configure(text=self._prefix())
        courses = ttk.Combobox(row, textvariable=self.course, state="readonly")
        courses.configure(postcommand=lambda: courses.configure(values=self._courses()))
        courses.bind("<<ComboboxSelected>>", lambda _: self._scan())
        courses.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ttk.Button(row, text="Scan", command=self._scan).pack(side="left", padx=(8, 0))

        lectures = _card(self, "Lectures")
        self.tree = ttk.Treeview(lectures, columns=("lecture", "status"), show="headings", height=8)
        self.tree.heading("lecture", text="LECTURE", anchor="w")
        self.tree.heading("status", text="STATUS", anchor="w")
        self.tree.column("lecture", width=int(px * 260))
        self.tree.column("status", width=int(px * 200))
        self.tree.pack(fill="x")

        actions = ttk.Frame(self, style="Root.TFrame")
        actions.pack(fill="x", pady=(4, 8))
        self.run_btn = ttk.Button(actions, text="▶  Run", style="Accent.TButton", command=self.start)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(actions, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=8)
        self.settings_btn = ttk.Button(actions, text="Cluster settings…", command=lambda: ClusterDialog(self))
        self.settings_btn.pack(side="left")
        self.status = ttk.Label(actions, style="Root.TLabel")
        self.status.pack(side="right")
        self._set_status("Ready", MUTED)

        self._progress_bar()
        self._scan()

    def busy(self) -> bool:
        return self.running

    def _scan(self) -> None:
        if self.running:  # the list is the run's progress; keep it until the run ends
            return
        folder = Path(self.base.get(), self.course.get())
        self.tree.delete(*self.tree.get_children())
        ready = bool(self.base.get() and self.course.get() and folder.is_dir())
        self.videos = pending(folder) if ready else []
        for i, video in enumerate(self.videos):
            self.tree.insert("", "end", iid=str(i), values=(video.relative_to(folder), "Waiting"))
        self.stage.configure(text=f"{len(self.videos)} lecture(s) to transcribe" if ready else "Choose a course")
        _save_settings(transcribe_course=self.course.get())

    def start(self) -> None:
        self._scan()
        course = Path(self.base.get(), self.course.get())
        if self.base.get() and self.course.get() and course.is_dir():
            ensure_transcripts(course)
        if not self.videos:
            messagebox.showinfo("Lecture Transcriber", "Every .mp4/.m4a/.mp3 in this course already has an .srt."
                                if self.course.get() else "Choose a course first.")
            return
        self.cluster = Cluster.load()  # fixed for the run, whatever the settings window does meanwhile
        if problems := self.cluster.problems():
            messagebox.showinfo("Lecture Transcriber", "Set up the cluster first:\n\n" + "\n".join(problems))
            ClusterDialog(self)
            return
        self.running = True
        self.stop_event.clear()
        self.current: dict[int, str] = {}
        self.rows = {i: ["Waiting", 0.0, time.monotonic()] for i in range(len(self.videos))}
        self.errors: dict[str, str] = {}
        self.warned = -WARN_EVERY  # when the last "connection lost" popup went up
        self.run_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._set_status("Running…", ACCENT)
        threading.Thread(target=self._run_all, daemon=True).start()
        self.after(200, self._tick)

    def _run_all(self) -> None:
        with ThreadPoolExecutor(PARALLEL) as pool:
            list(pool.map(self._transcribe, range(len(self.videos))))
        self.events.put(None)

    def _transcribe(self, i: int) -> None:
        video = self.videos[i]
        try:
            mp3 = video.with_suffix(".mp3")
            if not mp3.exists():
                self._step(i, "Converting to mp3")
                part = mp3.with_name(mp3.stem + ".part.mp3")  # a stopped run leaves no half mp3 behind
                try:
                    self._run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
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
            self.events.put((i, "  ·  ".join(done), 1.0))
        except Stopped:
            self.events.put((i, "Stopped", None))
        except Exception as e:  # one lecture failing shouldn't stop the others
            self.errors[str(video)] = str(e)
            self.events.put((i, "Failed", None))

    def _step(self, i: int, step: str, done: float = 0.0) -> None:
        """`done`: how much of the step is behind it, moving the bar toward the next step."""
        self.current[i] = step
        start = STEPS[step.split(" (")[0]]  # "Transcribing on the GPU (RTX 3090)"
        end = min((v for v in STEPS.values() if v > start), default=1.0)
        self.events.put((i, step, start + (end - start) * min(done, 1.0)))

    def _state(self, i: int, stem: str) -> tuple[str, str]:
        out = self._remote(i, ["ssh", *self.cluster.ssh_options(), self.cluster.target(),
                               self.cluster.state_script(stem)])
        state, _, detail = out.strip().partition("\n")
        if state == "missing":
            raise RuntimeError(f"No submit.sh in {self.cluster.folder} on the cluster. Copy this app's cluster folder "
                               "there and run setup.sh once (see the README), or fix the folder in Cluster settings.")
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
                self.events.put((i, "Connection lost, retrying", None))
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

    def _tick(self) -> None:
        finished = False
        while not self.events.empty():
            event = self.events.get()
            if event is None:
                finished = True
                continue
            i, status, fraction = event
            t0 = self.rows[i][2] if status == self.rows[i][0] else time.monotonic()  # the bar moved, the step didn't
            self.rows[i] = [status, self.rows[i][1] if fraction is None else fraction, t0]
        now = time.monotonic()
        for i, (status, _, t0) in self.rows.items():
            elapsed = int(now - t0)
            text = status if status.startswith(("Waiting", "Done", "Failed", "Stopped")) else \
                f"{status}  ·  {elapsed // 60}:{elapsed % 60:02d}"
            self.tree.set(str(i), "status", text)
        value = sum(r[1] for r in self.rows.values()) / len(self.rows)
        self.progress.configure(value=value * 100)
        self.percent.configure(text=f"{int(value * 100)}%")
        done = sum(r[0].startswith("Done") for r in self.rows.values())
        self.stage.configure(text=f"{done} of {len(self.rows)} transcribed")
        if finished:
            self._finished()
            return
        if any(r[0].startswith("Connection lost") for r in self.rows.values()) and now - self.warned > WARN_EVERY:
            messagebox.showwarning("Lecture Transcriber", "Lost the connection to the cluster. Check the VPN; "
                                   f"the app keeps retrying for {GIVE_UP // 60} min.")
            self.warned = time.monotonic()  # counted from when it's closed, so they don't pile up
        self.after(500, self._tick)

    def _finished(self) -> None:
        self.running = False
        self.run_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        if self.stop_event.is_set():
            self._set_status("Stopped", MUTED)
        elif self.errors:
            self._set_status(f"{len(self.errors)} failed", RED)
            messagebox.showerror("Lecture Transcriber", "\n\n".join(f"{v}:\n{e}" for v, e in self.errors.items()))
        else:
            self._set_status("Done", GREEN)

    def stop(self) -> None:
        with self.lock:
            self.stop_event.set()
            for proc in self.procs:
                proc.kill()


# (label, Cluster field, hint), in the settings window's two cards.
CONNECTION = [
    ("HOST", "host", "Host name, or a Host alias from your ~/.ssh/config (which can also hold the port and key)"),
    ("USER  ·  OPTIONAL", "user", "Your username on the cluster, if the alias doesn't set it"),
    ("KEY FILE  ·  OPTIONAL", "key", "Your private key, if the alias or ssh-agent doesn't provide it"),
    ("CLUSTER FOLDER", "folder", "Where you copied the cluster folder and ran setup.sh; relative to your home folder"),
    ("AUDIO FOLDER", "audio", "Where recordings are uploaded; relative to your home folder"),
]
JOBS = [
    ("PARTITION  ·  OPTIONAL", "partition", "Slurm partition; empty uses the cluster's default"),
    ("PREFERRED GPU  ·  OPTIONAL", "prefer_gpu", "Slurm GPU type to ask for, e.g. rtx_3090; empty takes any GPU"),
    ("FALLBACK GPU  ·  OPTIONAL", "fallback_gpu", "GPU type to switch to if the preferred one isn't free within a minute"),
    ("EXCLUDED NODES  ·  OPTIONAL", "exclude", "Nodes to avoid, comma-separated, e.g. ones that kill jobs at once"),
    ("CONDA ENV  ·  OPTIONAL", "env", "The env setup.sh made, if not ~/.conda/envs/whisper"),
]


class ClusterDialog(tk.Toplevel):
    """The Cluster settings window: how to reach the cluster and what jobs ask for."""

    def __init__(self, page: TranscriberPage) -> None:
        super().__init__(page)
        self.title("Cluster settings")
        self.configure(background=BG)
        self.transient(page.winfo_toplevel())
        self.resizable(True, False)
        self.minsize(560, 0)
        saved = Cluster.load()
        self.vars = {f.name: tk.StringVar(value=getattr(saved, f.name)) for f in fields(Cluster)}

        body = ttk.Frame(self, style="Root.TFrame", padding=(20, 16, 20, 16))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Saved on this computer only, never in the repo.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(0, 12))
        for title, rows in (("Connection", CONNECTION), ("Jobs", JOBS)):
            card = _card(body, title)
            for label, name, hint in rows:
                ttk.Label(card, text=label, style="Field.TLabel").pack(anchor="w")
                if name == "key":
                    field = ttk.Frame(card)
                    ttk.Entry(field, textvariable=self.vars[name]).pack(side="left", fill="x", expand=True)
                    ttk.Button(field, text="Browse…", command=self._browse_key).pack(side="left", padx=(8, 0))
                else:
                    field = ttk.Entry(card, textvariable=self.vars[name])
                field.pack(fill="x", pady=(2, 0))
                ttk.Label(card, text=hint, style="Muted.TLabel").pack(anchor="w", pady=(1, 8))

        actions = ttk.Frame(body, style="Root.TFrame")
        actions.pack(fill="x")
        ttk.Button(actions, text="Save", style="Accent.TButton", command=self._save).pack(side="left")
        ttk.Button(actions, text="Cancel", command=self.destroy).pack(side="left", padx=8)
        self.test_btn = ttk.Button(actions, text="Test connection", command=self._test)
        self.test_btn.pack(side="left")
        self.setup_btn = ttk.Button(actions, text="Set up cluster…", command=self._set_up)
        self.setup_btn.pack(side="left", padx=(8, 0))
        self.result = ttk.Label(body, style="Root.TLabel", wraplength=520, justify="left")
        self.result.pack(anchor="w", pady=(8, 0))
        self.bind("<Escape>", lambda _: self.destroy())
        self.closed = threading.Event()  # read by the setup thread, which mustn't call Tk itself
        self.bind("<Destroy>", lambda e: e.widget is self and self.closed.set())
        self.grab_set()

    def _cluster(self) -> Cluster:
        return Cluster(**{name: var.get().strip() for name, var in self.vars.items()})

    def _browse_key(self) -> None:
        start = Path.home() / ".ssh"
        path = filedialog.askopenfilename(parent=self, initialdir=start if start.is_dir() else None)
        if path:
            self.vars["key"].set(os.path.normpath(path))

    def _save(self) -> None:
        cluster = self._cluster()
        if problems := cluster.problems():
            messagebox.showerror("Cluster settings", "\n".join(problems), parent=self)
            return
        cluster.save()
        self.destroy()

    def _test(self) -> None:
        cluster = self._cluster()
        if problems := cluster.problems():
            self._show("\n".join(problems), RED)
            return
        self.test_btn.configure(state="disabled")
        self._show("Connecting…", MUTED)
        threading.Thread(target=lambda: self._report(check_cluster(cluster)), daemon=True).start()

    def _report(self, result: tuple[bool, str]) -> None:
        def show():
            if self.winfo_exists():
                self.test_btn.configure(state="normal")
                self.setup_btn.configure(state="normal")
                self._show(result[1], GREEN if result[0] else RED)
        self._later(show)

    def _later(self, fn) -> None:
        """Run `fn` on the UI thread, unless the window was closed meanwhile."""
        try:
            self.after(0, fn)
        except (tk.TclError, RuntimeError):
            pass

    def _show(self, text: str, color: str) -> None:
        self.result.configure(text=text, foreground=color)

    def _set_up(self) -> None:  # not _setup: Tk widgets use that name internally
        cluster = self._cluster()
        if problems := cluster.problems():
            self._show("\n".join(problems), RED)
            return
        if not messagebox.askokcancel(
                "Set up cluster",
                f"This copies the app's cluster code into {cluster.folder} on {cluster.host} (replacing the "
                "scripts there, not your results), then runs setup.sh there: it makes the Python env with "
                "conda and downloads the Whisper model (~3 GB).\n\nThe first time takes 10-30 minutes. It "
                "keeps running on the cluster if you close this window; press Set up cluster again to "
                "watch it.", parent=self):
            return
        self.test_btn.configure(state="disabled")
        self.setup_btn.configure(state="disabled")
        self._show("Connecting…", MUTED)
        threading.Thread(target=self._run_setup, args=(cluster,), daemon=True).start()

    def _run_setup(self, cluster: Cluster) -> None:
        def status(text: str) -> None:
            self._later(lambda: self.winfo_exists() and self._show(text, MUTED))
        try:
            result = set_up_cluster(cluster, status, self.closed.is_set)
        except Exception as e:  # noqa: BLE001 - shown to the user, never lost in a thread
            result = (False, str(e))
        if result[0]:
            cluster.save()
            result = (True, result[1] + " Settings saved.")
        self._report(result)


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
    folder = cluster.sh(cluster.folder)
    script = (f"cd {folder} 2>/dev/null || {{ echo nofolder; exit 0; }}; "
              "[ -f submit.sh ] && [ -f transcribe.sbatch ] && [ -f transcribe.py ] || { echo noscripts; exit 0; }; "
              "command -v sbatch > /dev/null || { echo noslurm; exit 0; }; echo ok")
    try:
        proc = _ssh(cluster, script)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"Couldn't connect: {e}"
    if proc.returncode:
        return False, "Couldn't connect: " + _failed(proc)
    answer = proc.stdout.strip().splitlines()[-1:] or [""]
    return {
        "ok": (True, "Connected. The cluster folder is set up."),
        "nofolder": (False, f"Connected, but there's no {cluster.folder} folder yet. Press Set up cluster."),
        "noscripts": (False, f"Connected, but {cluster.folder} is missing submit.sh, transcribe.sbatch or "
                             "transcribe.py. Press Set up cluster."),
        "noslurm": (False, "Connected, but sbatch isn't found there: is this a Slurm login node?"),
    }.get(answer[0], (False, f"Unexpected answer: {proc.stdout.strip()[-300:]}"))
