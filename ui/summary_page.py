"""The Summarize page: pick a course or a book's chapters and options, run main.py, follow its progress."""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from src import api_key, settings
from src.paths import FROZEN, REPO, data_dir, summary_command
from src.progress import Progress

from . import theme
from .state import AppState, in_thread
from .widgets import (Card, CourseCombo, PathField, RunPanel, Segmented, ToggleRow, button, field, label, row)

OUTPUT_RE = re.compile(r"^(?:Copied to|Done\. Wrote): (.+\.pdf)\s*$")
KEYS_URL = "https://console.anthropic.com/settings/keys"


def log_path() -> Path:
    return data_dir() / "last_run.log"


class WelcomeCard(Card):
    """Shown until there's an API key and a courses folder."""

    def __init__(self, state: AppState) -> None:
        super().__init__("Welcome! Two quick steps before your first summary")
        self.state = state
        self.key_title = label("1   Your Anthropic API key", "big")
        self.body.addWidget(self.key_title)
        self.body.addWidget(label(
            f'Create one at <a href="{KEYS_URL}">console.anthropic.com</a> (API keys), and add credit under '
            "Billing. It's saved in Windows Credential Manager, not in a file.", "hint", wrap=True))
        self.body.itemAt(self.body.count() - 1).widget().setOpenExternalLinks(True)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-…")
        self.save_btn = button("Save key", "primary", self._save_key)
        self.key.returnPressed.connect(self._save_key)
        self.body.addLayout(row(self.key, self.save_btn))
        self.key_result = label(wrap=True)
        self.body.addWidget(self.key_result)
        self.body.addSpacing(6)
        self.folder_title = label("2   Your courses folder", "big")
        self.body.addWidget(self.folder_title)
        self.body.addWidget(label("The folder with one subfolder per course, each holding its Lectures "
                                  "(and Exercises, Exams, Recordings).", "hint", wrap=True))
        self.body.addLayout(row(button("Choose folder…", on_click=lambda: state.choose_base(self)), None))
        state.base_changed.connect(self.refresh)
        state.key_changed.connect(self.refresh)
        self.refresh()

    def _save_key(self) -> None:
        key = self.key.text().strip()
        if not key:
            return
        self.save_btn.setEnabled(False)
        self._show("Checking the key…", "muted")
        in_thread(lambda: api_key.check(key), lambda result: self._checked(key, result))

    def _checked(self, key: str, result) -> None:
        self.save_btn.setEnabled(True)
        ok, msg = result if isinstance(result, tuple) else (False, str(result))
        if not ok:
            self._show(msg, "danger")
            return
        try:
            api_key.save(key)
        except Exception as e:  # noqa: BLE001
            self._show(str(e), "danger")
            return
        self.key.clear()
        self._show("Saved. " + msg, "success")
        self.state.key_changed.emit()

    def _show(self, text: str, tone: str) -> None:
        self.key_result.setText(text)
        theme.restyle(self.key_result, tone=tone)

    def refresh(self) -> None:
        has_key, has_base = bool(api_key.get()), bool(self.state.base)
        self.key_title.setText(("✓   " if has_key else "1   ") + "Your Anthropic API key")
        self.folder_title.setText(("✓   " if has_base else "2   ") + "Your courses folder")
        self.setVisible(not (has_key and has_base))


class SummaryPage(QWidget):
    name, title = "summarize", "Summarize"
    subtitle = "Turn a course's lectures, or a textbook's chapters, into one study PDF."

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.proc: QProcess | None = None
        self.saved = settings.get("summary") or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        lay.addWidget(WelcomeCard(state))

        source = Card("Source")
        self.mode = Segmented([("Course", "course"), ("Book", "book")], self.saved.get("mode", "course"))
        self.mode.changed.connect(self._sync_mode)
        source.body.addWidget(self.mode)
        self.course = CourseCombo(lambda: state.base, editable=True)
        self.course.lineEdit().setPlaceholderText("Choose or type a course")
        self.course.set_course(self.saved.get("course", ""))
        state.base_changed.connect(lambda _: self.course.set_course(""))
        self.course_panel = QWidget()
        cp = QVBoxLayout(self.course_panel)
        cp.setContentsMargins(0, 4, 0, 0)
        cp.addLayout(field("Course", row(self.course, button("Check folders", on_click=self._check_folders)),
                           "A folder in your courses folder, with the lecture PDFs in a Lectures subfolder."))
        source.body.addWidget(self.course_panel)

        self.book_panel = QWidget()
        bp = QVBoxLayout(self.book_panel)
        bp.setContentsMargins(0, 4, 0, 0)
        bp.setSpacing(12)
        self.book = PathField("pdf", "The textbook PDF", start=lambda: state.base)
        self.book.setText(self.saved.get("book", ""))
        bp.addLayout(field("Book PDF", self.book, "Its chapters are found from the PDF's bookmarks."))
        self.chapters = QLineEdit(self.saved.get("chapters", ""))
        self.chapters.setPlaceholderText("e.g. 1-5 or 1,3,5")
        self.chapters.setMaximumWidth(220)
        bp.addLayout(field("Chapters", self.chapters))
        self.focus = PathField("pdf", "Optional", start=lambda: state.base)
        bp.addLayout(field("Focus PDF", self.focus, "An assignment the summary should go deep on. Optional."))
        source.body.addWidget(self.book_panel)
        lay.addWidget(source)

        options = Card("Options")
        self.exercises = ToggleRow("Include exercises", "Also summarize exercise and tutorial units")
        self.tests = ToggleRow("Add past-exam practice", "A worked question from the course's past exams after "
                                                         "each chapter (needs an Exams folder)")
        self.keep = ToggleRow("Keep my highlights", "Carry the highlights and notes in the current PDF into the new one",
                              True)
        self.open_when_ready = ToggleRow("Open the PDF when it's ready", "", bool(settings.get("open_when_ready")))
        self.open_when_ready.toggle.toggled.connect(lambda on: settings.save(open_when_ready=on))
        for w in (self.exercises, self.tests, self.keep, self.open_when_ready):
            options.body.addWidget(w)
        self.adv_btn = button("Advanced options", "link", self._toggle_advanced, icon="")
        options.body.addLayout(row(self.adv_btn, None))
        self.advanced = QWidget()
        av = QVBoxLayout(self.advanced)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(12)
        self.instructions = QLineEdit()
        self.instructions.setPlaceholderText('e.g. "Explain unfamiliar words in a footnote"')
        av.addLayout(field("Extra instructions", self.instructions))
        self.rebuild = QLineEdit()
        self.rebuild.setPlaceholderText("e.g. 3 or 2,4")
        self.rebuild.setMaximumWidth(220)
        av.addLayout(field("Make again", self.rebuild, "Lecture numbers to write again, ignoring what's saved."))
        self.no_cache = ToggleRow("Make everything again", "Ignore every saved result (new API calls for every lecture)")
        av.addWidget(self.no_cache)
        self.advanced.hide()
        options.body.addWidget(self.advanced)
        lay.addWidget(options)

        self.panel = RunPanel("Make summary")
        self.panel.run_btn.clicked.connect(self.start)
        self.panel.stop_btn.clicked.connect(self.stop)
        self.open_btn = button("Open PDF", icon="", on_click=self._open)
        self.folder_btn = button("Show in folder", icon="", on_click=self._reveal)
        for b in (self.open_btn, self.folder_btn):
            b.hide()
            self.panel.extra.addWidget(b)
        self.panel.set_progress(0, "")
        lay.addWidget(self.panel)
        lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self._tick)
        self._sync_mode(self.mode.value())

    # -- form ---------------------------------------------------------------------------------------------
    def _sync_mode(self, mode: str) -> None:
        self.course_panel.setVisible(mode == "course")
        self.book_panel.setVisible(mode == "book")

    def _toggle_advanced(self) -> None:
        self.advanced.setVisible(not self.advanced.isVisible())
        self.adv_btn.setIcon(theme.glyph("" if self.advanced.isVisible() else "", theme.T["accent"]))

    def _error(self, text: str, actions=()) -> None:
        self.panel.banner.show_message("error", text, list(actions))

    def _check_folders(self) -> None:
        from src.config import ensure_course_folders
        name = self.course.currentText().strip()
        if not self.state.base or not name:
            self._error("Choose your courses folder and a course first.")
            return
        course = Path(self.state.base) / name
        if not course.is_dir() and QMessageBox.question(self, "Create course", f"Create the course folder?\n\n{course}") \
                != QMessageBox.Yes:
            return
        course.mkdir(parents=True, exist_ok=True)
        made = ensure_course_folders(course)
        self.course.set_course(name)
        self.panel.banner.show_message("success", "Created " + ", ".join(str(d.relative_to(course)) for d in made)
                                       if made else "All the course's folders are in place.")

    def _args(self) -> list[str] | None:
        if self.mode.value() == "course":
            name = self.course.currentText().strip()
            course = Path(self.state.base, name)
            if not self.state.base:
                self._error("Choose your courses folder first.", [("Choose…", lambda: self.state.choose_base(self))])
                return None
            if not name or not course.is_dir():
                self._error(f"No course folder at {course}." if name else "Choose a course.")
                return None
            args = ["--course-dir", str(course)]
        else:
            if not Path(self.book.text()).is_file():
                self._error("Choose the book PDF.")
                return None
            if not self.chapters.text().strip():
                self._error("Enter the chapters, e.g. 1-5 or 1,3,5.")
                return None
            args = ["--book", self.book.text(), "--chapters", self.chapters.text().strip()]
            if self.focus.text():
                if not Path(self.focus.text()).is_file():
                    self._error("The focus PDF doesn't exist.")
                    return None
                args += ["--focus", self.focus.text()]
        if self.instructions.text().strip():
            args += ["--instructions", self.instructions.text().strip()]
        if self.rebuild.text().strip():
            args += ["--rebuild", self.rebuild.text().strip()]
        if not self.keep.isChecked():
            args.append("--fresh-pdf")
        for toggle, flag in ((self.exercises, "--with-exercises"), (self.tests, "--with-tests"),
                             (self.no_cache, "--no-cache")):
            if toggle.isChecked():
                args.append(flag)
        return args

    # -- run ----------------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.proc is not None

    def start(self) -> None:
        if self.proc:
            return
        self.panel.banner.hide()
        if not api_key.get():
            self._error("Add your Anthropic API key first.", [("Open Settings", lambda: self.state.navigate.emit("settings"))])
            return
        args = self._args()
        if args is None:
            return
        settings.save(summary={"mode": self.mode.value(), "course": self.course.currentText().strip(),
                               "book": self.book.text(), "chapters": self.chapters.text().strip()})
        self.output: list[str] = []
        self.buffer = b""
        self.pdf_path: str | None = None
        self.stopped = False
        self.tracker = Progress(with_tests="--with-tests" in args, unit="Chapter" if "--book" in args else "Lecture")
        self.started = time.monotonic()
        self.open_btn.hide()
        self.folder_btn.hide()
        self.panel.running(True)
        self.panel.set_status("Running", "accent")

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
            self.output.append(line)
            if m := OUTPUT_RE.match(line):
                self.pdf_path = m.group(1)
            self.tracker.feed(line)

    def _elapsed(self) -> str:
        s = int(time.monotonic() - self.started)
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"

    def _tick(self) -> None:
        if self.proc:
            self.panel.set_progress(self.tracker.value(), self.tracker.label)
            self.panel.set_status(f"Running  ·  {self._elapsed()}", "accent")

    def _finished(self, code: int, status) -> None:
        if not self.proc:
            return
        if self.buffer:
            self.output.append(self.buffer.decode("utf-8", "replace") + "\n")
        self.timer.stop()
        self.proc.deleteLater()
        self.proc = None
        self.panel.running(False)
        log_path().write_text("".join(self.output), encoding="utf-8")
        took = self._elapsed()
        if code == 0 and status == QProcess.NormalExit:
            self.panel.set_progress(1.0, "Your summary is ready", "done")
            self.panel.set_status(f"Done in {took}", "success")
            if self.pdf_path:
                self.open_btn.show()
                self.folder_btn.show()
                if self.open_when_ready.isChecked():
                    os.startfile(self.pdf_path)
            self.state.notify("Summary ready", Path(self.pdf_path).name if self.pdf_path else "Done")
        elif self.stopped:
            self.panel.set_progress(None, "Stopped")
            self.panel.set_status("Stopped", "muted")
        else:
            self.panel.set_progress(None, "Failed", "failed")
            self.panel.set_status("Failed", "danger")
            tail = "".join(self.output[-8:]).strip() or f"Exit code {code}"
            self._error(f"The run failed:\n{tail}", [("Show full log", lambda: os.startfile(log_path())),
                                                     ("Copy", lambda: QApplication.clipboard().setText(tail))])
            self.state.notify("Summary failed", tail.splitlines()[-1][:120])

    def _open(self) -> None:
        if self.pdf_path and Path(self.pdf_path).exists():
            os.startfile(self.pdf_path)

    def _reveal(self) -> None:
        if self.pdf_path:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self.pdf_path)])

    def stop(self) -> None:
        if self.proc:
            self.stopped = True
            self.proc.kill()

    def shutdown(self) -> None:
        if self.proc:
            self.stop()
            self.proc.waitForFinished(3000)
