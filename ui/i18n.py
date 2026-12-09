"""The interface's language: English or Hebrew (Settings > Language), right to left in Hebrew.

Every text the interface shows goes through t(), written in English: t("Make summary"), or with
placeholders, t("Done in {took}", took=took). In Hebrew t() returns its entry in ui/i18n_he.py
(tests/test_i18n.py checks that every t() text has one, so a new English text needs its Hebrew too).
Texts that come from the engine (src/: progress steps, the course scan, transcription statuses) go
through tx(), which knows their shapes.

The language is read once, at startup: changing it restarts the app (Settings).
"""
from __future__ import annotations

import os
import re

from src import settings

LANGUAGES = [("English", "en"), ("עברית", "he")]


def _language() -> str:
    lang = os.environ.get("COURSE_SUMMARIZER_LANG") or settings.get("language", "en")
    return lang if lang in dict((v, k) for k, v in LANGUAGES) else "en"


LANG = _language()


def hebrew() -> bool:
    return LANG == "he"


def t(text: str, **values) -> str:
    """`text` in the interface's language, with {placeholders} filled from `values`."""
    if LANG == "he":
        from .i18n_he import HE
        text = HE.get(text, text)
    return text.format(**values) if values else text


# Texts from src/, by shape: (pattern, Hebrew with the pattern's groups as {1}, {2}, …). Each part of a
# "  ·  "-joined line is matched on its own.
_ENGINE = [
    (r"(Lecture|Chapter|Unit) (\d+) of (\d+)", "{1} {2} מתוך {3}"),
    (r"Writing topics (\d+)–(\d+)", "כותב נושאים {1}–{2}"),
    (r"(\d+) lectures?", "{1} הרצאות"),
    (r"(\d+) lectures? \((\d+) PowerPoint\)", "{1} הרצאות ({2} PowerPoint)"),
    (r"(\d+) exercises?", "{1} תרגולים"),
    (r"(\d+) transcripts?", "{1} תמלולים"),
    (r"(\d+) past exams?", "{1} מבחני עבר"),
    (r"(\d+) of (\d+) summarized already \(free\)", "{1} מתוך {2} כבר סוכמו (בחינם)"),
    (r"(Transcribing on the GPU|Waiting for a GPU) \((.+)\)", "{1} ({2})"),
]
_SINGULAR = {"הרצאות": "הרצאה", "תרגולים": "תרגול", "תמלולים": "תמלול", "מבחני עבר": "מבחן עבר"}
_WORDS = {
    "Lecture": "הרצאה", "Chapter": "פרק", "Unit": "יחידה", "Done": "הסתיים",
    "Starting…": "מתחיל…", "Waiting": "ממתין", "From cache": "מהשמור", "Reading the material": "קורא את החומר",
    "Planning topics": "מתכנן נושאים", "Writing key terms": "כותב מונחי מפתח",
    "Finding an exam question": "מחפש שאלת מבחן", "none summarized yet": "עוד לא סוכם כלום",
    "Converting to mp3": "ממיר ל־mp3", "Uploading": "מעלה", "Waiting for a GPU": "ממתין ל־GPU",
    "Transcribing on the GPU": "מתמלל על ה־GPU", "Downloading": "מוריד", "Stopped": "נעצר", "Failed": "נכשל",
    "Connection lost, retrying": "החיבור אבד, מנסה שוב", "kept the existing .txt": "נשמר קובץ ה־.txt הקיים",
    "Pulling master from GitHub": "מושך את master מ־GitHub", "Updating the Python packages": "מעדכן את חבילות Python",
}


def _part(text: str) -> str:
    if text in _WORDS:
        return _WORDS[text]
    for pattern, hebrew_text in _ENGINE:
        if m := re.fullmatch(pattern, text):
            out = hebrew_text.format("", *(_WORDS.get(g, g) for g in m.groups()))
            if m.group(1) == "1":
                for many, one in _SINGULAR.items():
                    out = out.replace(many, one)
            return out
    return text


def tx(text: str) -> str:
    """A text from the engine (src/), in the interface's language; English shapes it doesn't know stay."""
    if LANG != "he" or not text:
        return text
    return "  ·  ".join(_part(p) for p in text.split("  ·  "))
