"""The interface's languages (ui/i18n.py): every English text has its Hebrew, with the same placeholders."""
import ast
import re
import string
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui"


def _texts() -> set[str]:
    """Every text the interface gives t(), as written in the code, plus the ones it looks up by key."""
    out = set()
    for path in UI.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t" and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                out.add(node.args[0].value)
    from src.transcribe import CONNECTION, JOBS
    from ui.transcribe_page import CLUSTER_MESSAGES
    out |= set(CLUSTER_MESSAGES.values())
    out |= {"the macOS Keychain", "Windows Credential Manager"}  # api_key.STORE_NAME on each system
    out |= {s for name, _, hint, _ in CONNECTION + JOBS for s in (name, hint)}
    return out


def _fields(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def test_every_interface_text_has_hebrew_with_the_same_placeholders():
    from ui.i18n_he import HE
    missing = sorted(_texts() - HE.keys())
    assert not missing, "Add these to ui/i18n_he.py:\n" + "\n".join(missing)
    for english, hebrew in HE.items():
        assert _fields(hebrew) <= _fields(english), english  # a Hebrew text may leave a number out ("one run")
        assert hebrew.count("<a ") == english.count("<a "), english


def test_t_fills_placeholders_and_falls_back_to_english(monkeypatch):
    from ui import i18n
    monkeypatch.setattr(i18n, "LANG", "he")
    assert i18n.t("Done in {took}", took="1:05") == "הסתיים תוך 1:05"
    assert i18n.t("Not a known text {x}", x=1) == "Not a known text 1"
    monkeypatch.setattr(i18n, "LANG", "en")
    assert i18n.t("Done in {took}", took="1:05") == "Done in 1:05"


def test_engine_texts_in_hebrew(monkeypatch):
    from ui import i18n
    monkeypatch.setattr(i18n, "LANG", "he")
    assert i18n.tx("Lecture 3 of 12  ·  Writing topics 3–4") == "הרצאה 3 מתוך 12  ·  כותב נושאים 3–4"
    assert i18n.tx("12 lectures (3 PowerPoint)  ·  1 exercise  ·  7 of 12 summarized already (free)") == \
        "12 הרצאות (3 PowerPoint)  ·  1 תרגול  ·  7 מתוך 12 כבר סוכמו (בחינם)"
    assert i18n.tx("Transcribing on the GPU (RTX 3090)") == "מתמלל על ה־GPU (RTX 3090)"
    assert i18n.tx("Something new") == "Something new"


def test_the_language_comes_from_settings(monkeypatch, tmp_path):
    from src import settings
    from ui import i18n
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "app_settings.json")
    monkeypatch.delenv("COURSE_SUMMARIZER_LANG")
    assert i18n._language() == "en"
    settings.save(language="he")
    assert i18n._language() == "he"
    settings.save(language="xx")
    assert i18n._language() == "en"
