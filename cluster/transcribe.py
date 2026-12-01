"""Transcribe a Hebrew audio file to SRT with faster-whisper (ivrit.ai large-v3).

Usage: transcribe.py AUDIO [OUT_DIR]
Env:   MIN_DURATION       seconds; shorter audio is rejected as a probably cut-off upload
                          (default 600, 0 turns the check off).
       TRANSCRIPTION_DIR  the folder with the model and output/ (default: this script's folder)
       WHISPER_MODEL_DIR  the model (default: models/ivrit-large-v3 in that folder, made by setup.sh)

The Course Summarizer app parses this script's log: keep the "audio duration: <min> min" line
and the "[hh:mm:ss,mmm] N segments" progress lines.
"""
import os
import re
import sys
import time
from pathlib import Path

import ctranslate2
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

BASE = Path(os.environ.get("TRANSCRIPTION_DIR") or Path(__file__).resolve().parent)
MODEL_DIR = Path(os.environ.get("WHISPER_MODEL_DIR") or BASE / "models" / "ivrit-large-v3")
SR = 16000

# The model copies bidi controls (mostly an unclosed U+202B) and dialogue dashes from the
# subtitles it was trained on. Same rule the app uses when reading transcripts.
BIDI = re.compile("[‎‏‪-‮⁦-⁩]")
DIALOGUE_DASH = re.compile(r"^-(?!\d)\s*")


def clean(text):
    text = " ".join(BIDI.sub("", text).split())
    return DIALOGUE_DASH.sub("", text)


def ts(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def pick_compute_type():
    supported = ctranslate2.get_supported_compute_types("cuda")
    compute_type = next(c for c in ("float16", "int8_float32", "float32") if c in supported)
    return compute_type, supported


def main(audio_path, out_dir):
    audio_path = Path(audio_path)
    out_dir = Path(out_dir)
    if not audio_path.is_file():
        sys.exit(f"audio file not found: {audio_path}")
    min_duration = float(os.environ.get("MIN_DURATION", 600))

    # Decode first, so a bad or cut-off file fails before the model is loaded onto the GPU.
    audio = decode_audio(str(audio_path), sampling_rate=SR)
    duration = len(audio) / SR
    print(f"audio duration: {duration / 60:.1f} min", flush=True)
    if duration < min_duration:
        sys.exit(f"audio is only {duration:.0f}s long; the upload was probably cut off "
                 f"(set MIN_DURATION=0 to allow short audio)")

    compute_type, supported = pick_compute_type()
    print(f"compute_type={compute_type} (supported: {sorted(supported)})", flush=True)
    model = WhisperModel(str(MODEL_DIR), device="cuda", compute_type=compute_type, cpu_threads=8)
    segments, _ = model.transcribe(
        audio,
        language="he",
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    srt_path = out_dir / f"{audio_path.stem}.srt"
    txt_path = out_dir / f"{audio_path.stem}.txt"
    # Write to .part files and rename at the end, so a half-finished run never looks like a result.
    srt_part = srt_path.with_suffix(".srt.part")
    txt_part = txt_path.with_suffix(".txt.part")
    start = time.time()
    n = 0
    try:
        with open(srt_part, "w", encoding="utf-8") as srt, open(txt_part, "w", encoding="utf-8") as txt:
            for seg in segments:
                text = clean(seg.text)
                if not text:
                    continue
                n += 1
                srt.write(f"{n}\n{ts(seg.start)} --> {ts(seg.end)}\n{text}\n\n")
                txt.write(text + "\n")
                if n % 50 == 0:
                    srt.flush()
                    txt.flush()
                    print(f"[{ts(seg.end)}] {n} segments, {time.time() - start:.0f}s elapsed", flush=True)
        if n == 0:
            sys.exit("no speech found; output is empty")
        srt_part.replace(srt_path)
        txt_part.replace(txt_path)
    finally:
        srt_part.unlink(missing_ok=True)
        txt_part.unlink(missing_ok=True)
    print(f"done in {(time.time() - start) / 60:.1f} min -> {srt_path}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: transcribe.py AUDIO [OUT_DIR]")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else str(BASE / "output"))
