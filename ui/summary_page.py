"""The Summarize page: pick a course or a book's chapters and options, run main.py, follow its progress."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from src import api_key, settings
from src.paths import FROZEN, REPO, data_dir, is_mac, open_path, reveal, summary_command
from src.course_scan import scan_course
from src.progress import Progress

from . import theme
from .i18n import t, tx
from .chapter_list import ChapterList
from .costs_page import money
from .state import AppState, in_thread
from .widgets import (Card, CourseCombo, PathField, RunPanel, Segmented, ToggleRow, button, field, info_badge,
                      label, row)

# The models a summary can be written with (main.py --model), cheapest first; the first is the default.
MODELS = [("Haiku 5.5", "claude-haiku-5-5", t("Fast and cheap. The default.")),
          ("Sonnet 5.5", "claude-sonnet-5-5", t("Better writing, about 20 times Haiku's price.")),
          ("Opus 5.5", "claude-opus-5-5", t("The most thorough, about 40 times Haiku's price."))]

OUTPUT_RE = re.compile(r"^(?:Copied to|Done\. Wrote): (.+\.pdf)\s*$")
SKIPPED = "Skipped (not summarized yet): "

# What each row is and what to put there: the (!) next to it shows this on hover.
HELP = {
    "course": t("A folder in your courses folder. Put the lecture slides in its Lectures subfolder, as PDF or "
              "PowerPoint (.pptx, .ppt) files; PowerPoint files are turned into PDFs once and reused. "
              "Check folders creates any missing subfolders (Lectures, Exercises, Exams, Recordings)."),
    "lectures": t("Which lectures to summarize. Leave empty for all of them, or give one (3), a range (3-5) or "
                "3- for lecture 3 to the end. The numbers come from the file names (L3 - Intro.pdf is lecture 3). "
                "A range gets its own PDF, e.g. NLP_summary_L3-5.pdf."),
    "book": t("A textbook PDF. Its chapters are found from the PDF's bookmarks."),
    "chapters": t("The chapter numbers to summarize: one (4), a range (1-5) or a list (1,3,5)."),
    "focus": t("Optional: an assignment PDF. The summary goes deep on what the assignment needs."),
    "model": t("The Claude model that writes the summary. Each model's summaries are saved apart, so switching "
             "makes every lecture again (and costs again); switching back finds the old ones."),
    "exercises": t("Also summarize the exercise and tutorial units, not just the lectures."),
    "tests": t("After each chapter, add a question from the course's past exams with a worked solution. "
             "Needs an Exams folder in the course."),
    "keep": t("Carry the highlights and notes you made in the current summary PDF into the new one. "
            "Ones on text that changed can't be placed; they stay in a saved copy of the old PDF."),
    "open": t("Open the summary in your PDF reader as soon as it's ready."),
    "add_to": t("Add the lectures or chapters you make now to a summary PDF made earlier, on this computer or "
                "sent to you by someone else (made with this app). Its pages, highlights and notes stay as they "
                "are; the new ones go before the back cover, with their entries added to its table of contents "
                "and the page numbers carried on."),
    "instructions": t("Anything extra the summary should do, in your own words, "
                    "e.g. \"Explain unfamiliar words in a footnote\". Changing it makes every lecture again."),
    "rebuild": t("Lecture numbers to write again from scratch, e.g. 3 or 2,4. The rest come from what's saved, "
               "so only these cost API calls."),
    "no_cache": t("Ignore every saved result and write every lecture again. Each lecture is a new API call, "
                "so this costs the most."),
    "combine": t("After summarizing lectures in parts (L1-4, L5-8, …), press this to make one PDF of the whole "
               "course from what's already been summarized. Nothing is sent to Claude, it takes seconds, and "
               "your highlights from the part PDFs come along. Lectures you haven't summarized yet are left out."),
}


BILLING_URL = "https://console.anthropic.com/settings/billing"
LIMITS_URL = "https://console.anthropic.com/settings/limits"

# What a failed run's output says, and what to tell the user instead: (words in the output, message, fix).
# The fix is "settings" (Settings page), "billing" (Anthropic's billing page), "limits" (its spending
# limits page), "wait" (nothing to do but wait) or None. A message's {when} is filled with the date the output says access comes back.
FRIENDLY = [
    (("api usage limits",), t("You've reached the monthly spending limit you set in your Anthropic account, so "
                              "Claude stopped answering. Raise the limit in the Anthropic Console (Settings → "
                              "Limits), or wait until {when}, when it starts over."), "limits"),
    (("overloaded_error", "error code: 529"), t("Claude is overloaded right now. Wait a few minutes and run "
                                                "again."), "wait"),
    (("credit balance",), t("Your Anthropic account is out of credit. Add credit, then run again "
                          "(summarized chapters are kept, so it picks up where it stopped)."), "billing"),
    (("invalid x-api-key", "authentication_error", "authenticationerror", "error code: 401"),
     t("Claude didn't accept your API key. Check it in Settings."), "settings"),
    (("rate limit", "rate_limit_error", "error code: 429"),
     t("Claude is getting too many requests right now. Wait a few minutes and run again."), None),
    (("is it open in a pdf reader",), t("The summary PDF is open in another program. Close it and run again "
                                      "(it's quick: the chapters are saved)."), None),
    (("already in ",), t("Some of the lectures or chapters you chose are already in that summary. Choose only "
                         "new ones."), None),
    (("doesn't look like a summary",), t("That PDF wasn't made by Course Summarizer, so new chapters can't be "
                                         "added to it."), None),
    (("no summary it came from was found",), t("That PDF lost its links when it was exported (from GoodNotes, "
                                               "say). Put the original summary PDF in the course folder and run "
                                               "again."), None),
    (("has no such lecture",), t("No lectures in the range you chose. Pick lectures from the list, or clear "
                               "the Lectures box for all of them."), None),
]


# Said after the message when Resume is offered.
RESUME_NOTE = t("Then press Resume: what's already summarized is saved, so it carries on from where it stopped.")

# Failures that running again with the same choices can't get past: no Resume button for them.
NOT_RESUMABLE = ("already in ", "doesn't look like a summary", "no summary it came from was found",
                 "has no such lecture", "--add-to needs")


def friendly_error(lines: list[str]) -> tuple[str, str | None] | None:
    """A plain message (and its fix) for a failed run's output, or None when it's not one we know."""
    text = "".join(lines[-40:]).lower()
    for words, message, fix in FRIENDLY:
        if any(w in text for w in words):
            if "{when}" in message:
                when = re.search(r"regain access on (\d{4}-\d{2}-\d{2})", text)
                message = message.format(when=when.group(1) if when else t("the start of next month"))
            return message, fix
    return None


def resumable(lines: list[str], args: list[str]) -> bool:
    """Whether running the failed run (its output `lines`, its arguments `args`) again can carry on:
    everything summarized so far is saved, so it picks up where it stopped (after the user deals with what
    stopped it: credit, a limit, a busy Claude). Not after --no-cache or --rebuild: running those again would
    skip what's saved and pay again for what the failed run already finished."""
    if "--no-cache" in args or "--rebuild" in args:
        return False
    text = "".join(lines[-40:]).lower()
    return not any(w in text for w in NOT_RESUMABLE)


def log_path() -> Path:
    return data_dir() / "last_run.log"


class WelcomeCard(Card):
    """Shown until there's an API key and a courses folder."""

    def __init__(self, state: AppState) -> None:
        super().__init__(t("Welcome! Two quick steps before your first summary"))
        self.state = state
        self.key_title = label("", "big")
        self.body.addWidget(self.key_title)
        self.body.addWidget(label(t("It's saved in {store}, not in a file.", store=t(api_key.STORE_NAME)), "hint", wrap=True))
        self.body.addLayout(row(button(t("Open Settings"), on_click=lambda: state.navigate.emit("settings")), None))
        self.body.addSpacing(6)
        self.folder_title = label("", "big")
        self.body.addWidget(self.folder_title)
        self.body.addWidget(label(t("The folder with one subfolder per course, each holding its Lectures "
                                    "(and Exercises, Exams, Recordings)."), "hint", wrap=True))
        self.body.addLayout(row(button(t("Choose folder…"), on_click=lambda: state.choose_base(self)), None))
        state.base_changed.connect(self.refresh)
        state.key_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        has_key, has_base = bool(api_key.get()), bool(self.state.base)
        self.key_title.setText(("✓   " if has_key else "1   ") + t("Your Anthropic API key — add it in Settings"))
        self.folder_title.setText(("✓   " if has_base else "2   ") + t("Your courses folder"))
        self.setVisible(not (has_key and has_base))


class SummaryPage(QWidget):
    name, title = "summarize", t("Summarize")
    subtitle = t("Turn a course's lectures, or a textbook's chapters, into one study PDF.")

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.proc: QProcess | None = None
        self.last_args: list[str] = []  # the last run's arguments, for Resume
        self.saved = settings.get("summary") or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        lay.addWidget(WelcomeCard(state))

        source = Card(t("Source"))
        self.mode = Segmented([(t("Course"), "course"), (t("Book"), "book")], self.saved.get("mode", "course"))
        self.mode.changed.connect(self._sync_mode)
        source.body.addWidget(self.mode)
        self.course = CourseCombo(lambda: state.base, editable=True)
        self.course.lineEdit().setPlaceholderText(t("Choose or type a course"))
        self.course.set_course(self.saved.get("course", ""))
        state.base_changed.connect(lambda _: self.course.set_course(""))
        self.course_panel = QWidget()
        cp = QVBoxLayout(self.course_panel)
        cp.setContentsMargins(0, 4, 0, 0)
        cp.setSpacing(12)
        cp.addLayout(field(t("Course"), row(self.course, button(t("Check folders"), on_click=self._check_folders)),
                           HELP["course"]))
        self.course_info = label("", "hint", wrap=True)  # what the course folder holds (src/course_scan.py)
        cp.addWidget(self.course_info)
        self.lectures = QLineEdit(self.saved.get("lectures", ""))
        self.lectures.setPlaceholderText(t("All — or 3, 3-5, 3-"))
        self.lectures.setMaximumWidth(220)
        cp.addLayout(field(t("Lectures"), self.lectures, HELP["lectures"]))
        source.body.addWidget(self.course_panel)

        self.book_panel = QWidget()
        bp = QVBoxLayout(self.book_panel)
        bp.setContentsMargins(0, 4, 0, 0)
        bp.setSpacing(12)
        self.book = PathField("pdf", t("The textbook PDF"), start=lambda: state.base)
        self.book.setText(self.saved.get("book", ""))
        bp.addLayout(field(t("Book PDF"), self.book, HELP["book"]))
        self.chapters = QLineEdit(self.saved.get("chapters", ""))
        self.chapters.setPlaceholderText(t("e.g. 1-5 or 1,3,5"))
        self.chapters.setMaximumWidth(220)
        bp.addLayout(field(t("Chapters"), self.chapters, HELP["chapters"]))
        self.focus = PathField("pdf", t("Optional"), start=lambda: state.base)
        bp.addLayout(field(t("Focus PDF"), self.focus, HELP["focus"]))
        source.body.addWidget(self.book_panel)
        lay.addWidget(source)
        self.chapter_list = ChapterList(self.lectures)
        lay.addWidget(self.chapter_list)

        options = Card(t("Options"))
        saved_model = settings.get("model") or MODELS[0][1]
        self.model = Segmented([(name, mid) for name, mid, _ in MODELS],
                               saved_model if saved_model in [m[1] for m in MODELS] else MODELS[0][1])
        self.model_note = label("", "hint")
        self.model.changed.connect(self._model_changed)
        options.body.addLayout(field(t("Model"), row(self.model, self.model_note, None, spacing=12), HELP["model"]))
        self.exercises = ToggleRow(t("Include exercises"), HELP["exercises"])
        self.tests = ToggleRow(t("Add past-exam practice"), HELP["tests"])
        self.keep = ToggleRow(t("Keep my highlights"), HELP["keep"], True)
        self.open_when_ready = ToggleRow(t("Open the PDF when it's ready"), HELP["open"],
                                         bool(settings.get("open_when_ready")))
        self.open_when_ready.toggle.toggled.connect(lambda on: settings.save(open_when_ready=on))
        self.add_to_toggle = ToggleRow(t("Add to an existing summary"), HELP["add_to"])
        self.add_to_toggle.toggle.toggled.connect(self._add_to_toggled)
        for w in (self.exercises, self.tests, self.keep, self.open_when_ready, self.add_to_toggle):
            options.body.addWidget(w)
        self.add_to_panel = QWidget()
        ap = QVBoxLayout(self.add_to_panel)
        ap.setContentsMargins(0, 0, 0, 0)
        self.add_to = PathField("pdf", t("The summary PDF to add to"), start=lambda: state.base)
        ap.addLayout(field(t("Summary PDF"), self.add_to))
        self.add_to_panel.hide()
        options.body.addWidget(self.add_to_panel)
        self.adv_btn = button(t("Advanced options"), "link", self._toggle_advanced, icon="")
        options.body.addLayout(row(self.adv_btn, None))
        self.advanced = QWidget()
        av = QVBoxLayout(self.advanced)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(12)
        self.instructions = QLineEdit()
        self.instructions.setPlaceholderText(t('e.g. "Explain unfamiliar words in a footnote"'))
        av.addLayout(field(t("Extra instructions"), self.instructions, HELP["instructions"]))
        self.rebuild = QLineEdit()
        self.rebuild.setPlaceholderText(t("e.g. 3 or 2,4"))
        self.rebuild.setMaximumWidth(220)
        av.addLayout(field(t("Make again"), self.rebuild, HELP["rebuild"]))
        self.no_cache = ToggleRow(t("Make everything again"), HELP["no_cache"])
        av.addWidget(self.no_cache)
        self.advanced.hide()
        options.body.addWidget(self.advanced)
        lay.addWidget(options)

        self.panel = RunPanel(t("Make summary"))
        self.panel.run_btn.clicked.connect(lambda: self.start())
        self.panel.stop_btn.clicked.connect(self.stop)
        self.open_btn = button(t("Open PDF"), icon="", on_click=self._open)
        self.folder_btn = button(t("Show in folder"), icon="", on_click=self._reveal)
        for b in (self.open_btn, self.folder_btn):
            b.hide()
            self.panel.extra.addWidget(b)
        self.combine_btn = button(t("Combine into one PDF"), on_click=lambda: self.start(["--combine"]))
        self.combine_info = info_badge(HELP["combine"])
        self.panel.extra.addWidget(self.combine_btn)
        self.panel.extra.addWidget(self.combine_info)
        self.panel.set_progress(0, "")
        lay.addWidget(self.panel)
        lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self._tick)
        self._scans = 0  # the newest scan's number: an older one finishing late is dropped
        self.scan_timer = QTimer(self)  # typing a course name rescans once the typing stops
        self.scan_timer.setSingleShot(True)
        self.scan_timer.setInterval(300)
        self.scan_timer.timeout.connect(self._rescan)
        self.course.currentTextChanged.connect(lambda _: self.scan_timer.start())
        state.base_changed.connect(lambda _: self.scan_timer.start())
        self.instructions.editingFinished.connect(self._rescan)
        self.exercises.toggle.toggled.connect(self.chapter_list.set_exercises)
        self._sync_mode(self.mode.value())
        self._model_changed(self.model.value())

    # -- form ---------------------------------------------------------------------------------------------
    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._rescan()  # files may have come or gone while the app was elsewhere

    def _rescan(self) -> None:
        """Reads the chosen course folder in the background and shows what it holds."""
        if self.proc:  # the list is the run's progress; scan again when it ends
            return
        self._scans += 1
        number, name = self._scans, self.course.currentText().strip()
        folder = Path(self.state.base, name) if self.state.base and name else None
        if not folder or not folder.is_dir():
            self.course_info.setText("")
            self.chapter_list.set_scan(None)
            return
        model, extra = self.model.value(), self.instructions.text()

        def done(scan) -> None:
            if number != self._scans or self.proc:
                return
            if isinstance(scan, Exception):
                self.course_info.setText(t("Couldn't read the course folder: {error}", error=scan))
                self.chapter_list.set_scan(None)
                return
            self.course_info.setText(tx(scan.summary()) if scan.lectures or scan.exercises else
                                     t("No lectures here yet: put the slides in its Lectures folder."))
            self.chapter_list.set_scan(scan)

        in_thread(lambda: scan_course(folder, model, extra), done)

    def _sync_mode(self, mode: str) -> None:
        self.chapter_list.setVisible(mode == "course")
        self.course_panel.setVisible(mode == "course")
        self.book_panel.setVisible(mode == "book")
        self.combine_btn.setVisible(mode == "course")
        self.combine_info.setVisible(mode == "course")

    def _model_changed(self, model: str) -> None:
        settings.save(model=model)
        self.model_note.setText(next(note for _, mid, note in MODELS if mid == model))
        self._rescan()  # what's summarized already depends on the model

    def _add_to_toggled(self, on: bool) -> None:
        """Adding keeps the PDF's own pages, so its highlights stay without carrying them over."""
        self.add_to_panel.setVisible(on)
        self.keep.setVisible(not on)
        self.panel.run_btn.setText(t("Add to the summary") if on else t("Make summary"))

    def _toggle_advanced(self) -> None:
        self.advanced.setVisible(not self.advanced.isVisible())
        self.adv_btn.setIcon(theme.glyph("" if self.advanced.isVisible() else "", theme.T["accent"]))

    def _error(self, text: str, actions=()) -> None:
        self.panel.banner.show_message("error", text, list(actions))

    def _check_folders(self) -> None:
        from src.config import ensure_course_folders
        name = self.course.currentText().strip()
        if not self.state.base or not name:
            self._error(t("Choose your courses folder and a course first."))
            return
        course = Path(self.state.base) / name
        if not course.is_dir() and QMessageBox.question(self, t("Create course"), t("Create the course folder?") + f"\n\n{course}") \
                != QMessageBox.Yes:
            return
        course.mkdir(parents=True, exist_ok=True)
        made = ensure_course_folders(course)
        self.course.set_course(name)
        where = t("Put the lecture PDFs or PowerPoint files in Lectures.")
        self.panel.banner.show_message("success", t("Created {folders}.", folders=", ".join(
            str(d.relative_to(course)) for d in made)) + " " + where if made else
            t("All the course's folders are in place.") + " " + where)

    def _args(self, combine: bool = False) -> list[str] | None:
        """main.py's arguments for the form, or None after showing what's missing. Combine builds from
        what's already summarized, so the range and the make-again options don't apply to it."""
        if self.mode.value() == "course":
            name = self.course.currentText().strip()
            course = Path(self.state.base, name)
            if not self.state.base:
                self._error(t("Choose your courses folder first."), [(t("Choose…"), lambda: self.state.choose_base(self))])
                return None
            if not name or not course.is_dir():
                self._error(t("No course folder at {path}.", path=course) if name else t("Choose a course."))
                return None
            args = ["--course-dir", str(course)]
            if self.lectures.text().strip() and not combine:
                args += ["--lectures", self.lectures.text().strip()]
            elif self.add_to_toggle.isChecked() and not combine:
                self._error(t("Enter the lectures to add, e.g. 8-9."))
                return None
        else:
            if not Path(self.book.text()).is_file():
                self._error(t("Choose the book PDF."))
                return None
            if not self.chapters.text().strip():
                self._error(t("Enter the chapters, e.g. 1-5 or 1,3,5."))
                return None
            args = ["--book", self.book.text(), "--chapters", self.chapters.text().strip()]
            if self.focus.text():
                if not Path(self.focus.text()).is_file():
                    self._error(t("The focus PDF doesn't exist."))
                    return None
                args += ["--focus", self.focus.text()]
        # Always given, Combine too: the model is part of each saved summary's key.
        args += ["--model", self.model.value()]
        if self.instructions.text().strip():
            args += ["--instructions", self.instructions.text().strip()]
        if self.rebuild.text().strip() and not combine:
            args += ["--rebuild", self.rebuild.text().strip()]
        if self.add_to_toggle.isChecked() and not combine:
            if not Path(self.add_to.text()).is_file():
                self._error(t("Choose the summary PDF to add to."))
                return None
            args += ["--add-to", self.add_to.text()]
        elif not self.keep.isChecked():
            args.append("--fresh-pdf")
        for toggle, flag in ((self.exercises, "--with-exercises"), (self.tests, "--with-tests"),
                             (self.no_cache, "--no-cache")):
            if toggle.isChecked() and not (combine and flag == "--no-cache"):
                args.append(flag)
        return args

    # -- run ----------------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.proc is not None

    def start(self, extra_args: list[str] = ()) -> None:
        """Runs main.py with the form's arguments plus extra_args (["--combine"] for Combine)."""
        if self.proc:
            return
        self.panel.banner.hide()
        combine = "--combine" in extra_args
        if not combine and not api_key.get():  # Combine makes no Claude calls
            self._error(t("Add your Anthropic API key first."), [(t("Open Settings"), lambda: self.state.navigate.emit("settings"))])
            return
        args = self._args(combine)
        if args is None:
            return
        args += list(extra_args)
        settings.save(summary={"mode": self.mode.value(), "course": self.course.currentText().strip(),
                               "book": self.book.text(), "chapters": self.chapters.text().strip(),
                               "lectures": self.lectures.text().strip()})
        self._launch(args)

    def resume(self) -> None:
        """Runs the last run again, with the same choices even if the form changed since: the lectures (and
        the parts of a long one) it already summarized are saved, so it carries on from where it stopped."""
        if self.proc or not self.last_args:
            return
        self.panel.banner.hide()
        self._launch(self.last_args)

    def _launch(self, args: list[str]) -> None:
        self.last_args = list(args)
        self.output: list[str] = []
        self.buffer = b""
        self.pdf_path: str | None = None
        self.stopped = False
        self.cost = 0.0
        self.panel.cost.setText("")
        self.tracker = Progress(with_tests="--with-tests" in args, unit="Chapter" if "--book" in args else "Lecture")
        self.started = time.monotonic()
        self.open_btn.hide()
        self.folder_btn.hide()
        self.panel.running(True)
        self.combine_btn.setEnabled(False)
        self.chapter_list.set_running(True)
        self.panel.set_status(t("Running"), "accent")

        cmd = summary_command()
        self.proc = QProcess(self)
        self.proc.setProgram(cmd[0])
        self.proc.setArguments(cmd[1:] + args)
        self.proc.setWorkingDirectory(str(data_dir() if FROZEN else REPO))
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUTF8", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._failed_to_start)
        self.proc.start()
        self.timer.start()

    def _failed_to_start(self, error) -> None:
        if error == QProcess.FailedToStart and self.proc:
            self.output.append(f"Couldn't start {self.proc.program()}: {self.proc.errorString()}\n")
            self._finished(-1, QProcess.CrashExit)

    def _read(self) -> None:
        self.buffer += bytes(self.proc.readAllStandardOutput())
        *lines, self.buffer = self.buffer.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", "replace").rstrip("\r") + "\n"
            if line.startswith("@@USAGE@@"):  # the run's cost so far, after every Claude call: not for the log
                self._usage(line)
                continue
            self.output.append(line)
            if m := OUTPUT_RE.match(line):
                self.pdf_path = m.group(1)
            self.tracker.feed(line)

    def _usage(self, line: str) -> None:
        try:
            self.cost = float(json.loads(line[len("@@USAGE@@"):])["cost_usd"])
        except (ValueError, KeyError, TypeError):
            return
        self.panel.cost.setText(t("Cost so far: {cost}", cost=money(self.cost)))

    def _elapsed(self) -> str:
        s = int(time.monotonic() - self.started)
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"

    def _tick(self) -> None:
        if self.proc:
            self.panel.set_progress(self.tracker.value(), tx(self.tracker.label))
            self.chapter_list.show_progress(self.tracker.chapters)
            self.panel.set_status(t("Running") + f"  ·  {self._elapsed()}", "accent")

    def _finished(self, code: int, status) -> None:
        if not self.proc:
            return
        if self.buffer:
            self.output.append(self.buffer.decode("utf-8", "replace") + "\n")
        self.timer.stop()
        self.proc.deleteLater()
        self.proc = None
        self.panel.running(False)
        self.combine_btn.setEnabled(True)
        self.chapter_list.show_progress(self.tracker.chapters)
        self.chapter_list.set_running(False)
        self._rescan()  # what's summarized now
        log_path().write_text("".join(self.output), encoding="utf-8")
        took = self._elapsed()
        if code == 0 and status == QProcess.NormalExit:
            self.panel.set_progress(1.0, t("Your summary is ready"), "done")
            self.panel.set_status(t("Done in {took}", took=took), "success")
            if self.pdf_path:
                self.open_btn.show()
                self.folder_btn.show()
                if self.open_when_ready.isChecked():
                    open_path(self.pdf_path)
            if skipped := next((ln.strip() for ln in self.output if ln.startswith(SKIPPED)), None):
                self.panel.banner.show_message("info", skipped)
            what = Path(self.pdf_path).name if self.pdf_path else t("Done")
            self.state.notify(t("Summary ready"), what + "  ·  " + t("cost {cost}", cost=money(self.cost)) if self.cost else what)
            if self.cost:
                self.panel.cost.setText(t("Cost: {cost}", cost=money(self.cost)))
        elif self.stopped:
            self.panel.set_progress(None, t("Stopped"))
            self.panel.set_status(t("Stopped"), "muted")
        else:
            self.panel.set_progress(None, t("Failed"), "failed")
            self.panel.set_status(t("Failed"), "danger")
            tail = "".join(self.output[-8:]).strip() or f"Exit code {code}"
            actions = [(t("Show full log"), lambda: open_path(log_path())),
                       (t("Copy"), lambda: QApplication.clipboard().setText(tail))]
            if known := friendly_error(self.output):
                message, fix = known
                if fix == "settings":
                    actions.insert(0, (t("Open Settings"), lambda: self.state.navigate.emit("settings")))
                elif fix == "billing":
                    actions.insert(0, (t("Add credit"), lambda: open_path(BILLING_URL)))
                elif fix == "limits":
                    actions.insert(0, (t("Raise the limit"), lambda: open_path(LIMITS_URL)))
                if resumable(self.output, self.last_args):
                    actions.insert(0, (t("Resume"), self.resume))
                    if fix in ("limits", "wait"):
                        message += " " + RESUME_NOTE
                self._error(message, actions)
                self.state.notify(t("Summary failed"), message[:120])
            else:
                if resumable(self.output, self.last_args):
                    actions.insert(0, (t("Resume"), self.resume))
                self._error(t("The run failed:") + f"\n{tail}", actions)
                self.state.notify(t("Summary failed"), tail.splitlines()[-1][:120])

    def _open(self) -> None:
        if self.pdf_path and Path(self.pdf_path).exists():
            open_path(self.pdf_path)

    def _reveal(self) -> None:
        if self.pdf_path:
            reveal(self.pdf_path)

    def stop(self) -> None:
        if self.proc:
            self.stopped = True
            self.proc.kill()

    def shutdown(self) -> None:
        if self.proc:
            self.stop()
            self.proc.waitForFinished(3000)
