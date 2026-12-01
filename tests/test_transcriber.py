import re
from pathlib import Path

from src import transcribe as transcriber
from src.transcribe import Cluster, pending, progress, remote_stem, transcripts_dir


def test_pending_finds_lecture_recordings_without_subtitles(tmp_path):
    rec = tmp_path / "Course" / "Recordings"
    rec.mkdir(parents=True)
    for name in ("L1.mp4", "L1.srt", "L2.mp4", "L2.mp3", "L10.mp4", "lecture 3.mp4", "L4.mp3",
                 "L5.m4a", "L5.mp3", "L6.mp4", "L6.m4a", "L7.1.mp4", "L7.2.mp4", "L7.2.srt",
                 "L8.part.mp3"):
        (rec / name).touch()
    assert [p.name for p in pending(tmp_path)] == ["L2.mp4", "L4.mp3", "L5.m4a", "L6.mp4", "L7.1.mp4", "L10.mp4",
                                                          "lecture 3.mp4"]


def test_transcripts_dir_reuses_an_existing_one_or_makes_it(tmp_path):
    video = tmp_path / "L1.mp4"
    assert transcripts_dir(video) == tmp_path / "Transcripts" and (tmp_path / "Transcripts").is_dir()
    (tmp_path / "Transcripts").rmdir()
    (tmp_path / "תמלולים").mkdir()
    assert transcripts_dir(video) == tmp_path / "תמלולים"


def test_ensure_transcripts_makes_recordings_transcripts_only_when_missing(tmp_path):
    from src.transcribe import ensure_transcripts
    new = tmp_path / "new course"
    new.mkdir()
    assert ensure_transcripts(new) == new / "Recordings" / "Transcripts" and (new / "Recordings" / "Transcripts").is_dir()
    lower = tmp_path / "lower"
    (lower / "recordings").mkdir(parents=True)
    assert ensure_transcripts(lower) == lower / "recordings" / "Transcripts"
    assert [d.name for d in lower.iterdir()] == ["recordings"]  # no second Recordings folder
    kept = tmp_path / "kept"
    (kept / "Recordings" / "תמלולים").mkdir(parents=True)
    assert ensure_transcripts(kept) == kept / "Recordings" / "תמלולים"
    assert [d.name for d in (kept / "Recordings").iterdir()] == ["תמלולים"]


def test_remote_stem_is_shell_safe_ascii_and_stable(tmp_path):
    folder = tmp_path / "my course" / "הקלטות"
    folder.mkdir(parents=True)
    for name in ("Q&A.mp3", "Lecture 1. Intro.mp4", "הרצאה 3.mp4", "L [2] it's.m4a"):
        (video := folder / name).write_bytes(b"x")
        stem = remote_stem(video)
        assert re.fullmatch(r"[A-Za-z0-9._-]+_[0-9a-f]{10}", stem), stem
        assert remote_stem(video) == stem
    assert remote_stem(folder / "Q&A.mp3").startswith("Q_A_")
    assert remote_stem(folder / "Lecture 1. Intro.mp4").startswith("Lecture_1._Intro_")


def test_progress_reads_the_log_timestamp_against_the_audio_length():
    assert progress("60", "00:30:00") == 0.5
    assert progress("60", "15:00") == 0.25
    assert progress("", "00:30:00") == progress("60", "") == progress("0", "00:01:00") == progress("60", "x:1") == 0.0


def test_cluster_scripts_fill_in_the_stem_and_folders():
    # A bash "{ ...; }" left unescaped would make str.format raise on every poll.
    cluster = Cluster(host="gpu-login", folder="jobs/whisper", audio="/data/me/audio", exclude="node-[01-03]")
    for script in (cluster.state_script("L4_0df983b546"), cluster.start_script("L4_0df983b546")):
        assert "s=L4_0df983b546" in script
        assert """cd "$HOME"/jobs/whisper""" in script and "/data/me/audio" in script
    assert "export PARTITION='' PREFER_GPU='' FALLBACK_GPU='' EXCLUDE='node-[01-03]'\n" in cluster.start_script("x")
    assert "WHISPER_ENV=\"$HOME\"/envs/w" in Cluster(host="h", env="envs/w").start_script("x")


def test_cluster_settings_are_checked_before_they_reach_a_shell(tmp_path):
    assert Cluster(host="gpu-login").problems() == []
    assert Cluster(host="gpu-login", user="me", key=str(tmp_path)).problems()  # a folder, not a key file
    assert Cluster().problems() == ["Enter the cluster's host name or ssh alias."]
    for bad in (dict(host="h; rm -rf ~"), dict(host="h", folder="a b"), dict(host="h", audio="$(id)"),
                dict(host="-oProxyCommand=x"), dict(host="h", partition="main gpu")):
        assert Cluster(**bad).problems(), bad
    assert Cluster(host="h", user="me").target() == "me@h"


def test_set_up_cluster_uploads_lf_scripts_then_watches_setup(monkeypatch, tmp_path):
    import subprocess
    sent, uploaded = [], {}
    polls = iter(["-\nCollecting faster-whisper", "-\nDownloading the model", "0\nReady."])

    def fake_ssh(cluster, script, timeout=60):
        sent.append(script)
        out = ("ready" if "setup.alive" in script and "mkdir" in script else "started" if "setsid" in script
               else "ok" if "sbatch" in script else next(polls))
        return subprocess.CompletedProcess([], 0, out, "")

    def fake_run(cmd, **kw):
        assert cmd[0] == "scp" and cmd[-1] == "me@gpu-login:jobs/whisper/.incoming/"
        uploaded.update({Path(f).name: Path(f).read_bytes() for f in cmd if f.endswith((".sh", ".sbatch", ".py"))})
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(transcriber, "_ssh", fake_ssh)
    monkeypatch.setattr(transcriber.subprocess, "run", fake_run)
    monkeypatch.setattr(transcriber, "SETUP_POLL", 0)
    seen = []
    cluster = Cluster(host="gpu-login", user="me", folder="jobs/whisper", env="/opt/envs/w")
    ok, msg = transcriber.set_up_cluster(cluster, seen.append, lambda: False)
    assert ok and msg.startswith("Setup finished."), msg
    assert sorted(uploaded) == sorted(transcriber.CLUSTER_FILES)
    assert all(b"\r" not in data for data in uploaded.values())
    assert "Setting up: Downloading the model" in seen
    assert "export WHISPER_ENV=/opt/envs/w; setsid" in sent[1]


def test_set_up_cluster_reports_a_failed_setup(monkeypatch):
    import subprocess
    answers = iter(["running", "1\nconda not found. Load it first"])
    monkeypatch.setattr(transcriber, "_ssh", lambda c, s, timeout=60: subprocess.CompletedProcess([], 0, next(answers), ""))
    monkeypatch.setattr(transcriber, "SETUP_POLL", 0)
    ok, msg = transcriber.set_up_cluster(Cluster(host="h"), lambda _: None, lambda: False)  # already running: no upload
    assert not ok and "conda not found" in msg and "transcription/logs/setup.log" in msg


def test_cluster_settings_are_saved_locally(tmp_path, monkeypatch):
    from src import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    settings.save(base="C:/Courses")
    Cluster(host="gpu-login", prefer_gpu="rtx_3090").save()
    assert Cluster.load() == Cluster(host="gpu-login", prefer_gpu="rtx_3090")
    assert settings.get("base") == "C:/Courses"  # the other settings are kept


def test_transcribe_run_reports_each_lecture(monkeypatch, tmp_path):
    video = tmp_path / "L1.mp3"
    video.write_bytes(b"x")
    stem = remote_stem(video)
    answers = iter(["done\nNVIDIA GeForce RTX 3090\n00:04:10"])

    def fake_run(self, cmd, stdin=None, cwd=None):
        if cmd[0] == "scp":
            for ext in (".srt", ".txt"):
                Path(cmd[-1], stem + ext).write_text("t", encoding="utf-8")
            return ""
        return next(answers)

    monkeypatch.setattr(transcriber.TranscribeRun, "_run", fake_run)
    seen = []
    run = transcriber.TranscribeRun([video], Cluster(host="h"), lambda *e: seen.append(e))
    run.run()
    assert not run.errors and seen[-1] == (0, "Done  ·  RTX 3090  ·  04:10", 1.0)
    assert (tmp_path / "L1.srt").exists() and (tmp_path / "Transcripts" / "L1.txt").exists()
