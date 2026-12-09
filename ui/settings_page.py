"""The Settings page: API key, courses folder, appearance, the transcription cluster, and About."""
from __future__ import annotations

import os
from dataclasses import fields

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QGridLayout, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from src import api_key, settings, updater
from src.paths import data_dir, is_mac, open_path
from src.transcribe import CONNECTION, JOBS, Cluster, check_cluster, missing_tools, set_up_cluster

from . import theme
from .i18n import LANG, LANGUAGES, t
from .state import AppState, in_thread
from .updates import Updates, UpdatesCard
from .widgets import Banner, Card, PathField, Segmented, button, field, label, row

REPO_URL = updater.REPO_URL
KEYS_URL = "https://console.anthropic.com/settings/keys"


class _Status(QObject):
    text = Signal(str)


class SettingsPage(QWidget):
    name, title = "settings", t("Settings")
    subtitle = t("Saved on this computer only.")

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.closing = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # API key
        key = Card(t("Anthropic API key"), None, t("Summaries are written by Claude, through your own Anthropic account: "
                                                  "paste an API key here (it starts with sk-ant-). Save and test checks it "
                                                  "with one tiny request. Add credit under Billing on console.anthropic.com."))
        self.key_state = label("", tone="muted", wrap=True)
        key.body.addWidget(self.key_state)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText(t("Paste a new key: sk-ant-…"))
        self.key.returnPressed.connect(self._save_key)
        self.key_save = button(t("Save and test"), "primary", self._save_key)
        self.key_test = button(t("Test"), on_click=self._test_key)
        self.key_remove = button(t("Remove"), on_click=self._remove_key)
        key.body.addLayout(row(self.key, self.key_save, self.key_test, self.key_remove))
        link = label(t('Keys are made at <a href="{url}">console.anthropic.com</a>. The app keeps yours in {store}.',
                       url=KEYS_URL, store=t(api_key.STORE_NAME)), "hint", wrap=True)
        link.setOpenExternalLinks(True)
        key.body.addWidget(link)
        self.key_result = label(wrap=True)
        key.body.addWidget(self.key_result)
        lay.addWidget(key)

        # Courses folder
        folder = Card(t("Courses folder"), None, t("The folder with one subfolder per course. Both Summarize and "
                                                  "Transcribe pick their course from it."))
        self.base = PathField("folder", t("Choose a folder"))
        self.base.setText(state.base)
        self.base.picked.connect(state.set_base)
        self.base.edit.editingFinished.connect(lambda: os.path.isdir(self.base.text()) and state.set_base(self.base.text()))
        state.base_changed.connect(self.base.setText)
        folder.body.addWidget(self.base)
        lay.addWidget(folder)

        # Appearance
        look = Card(t("Appearance"), None, t("Light or dark colors. System follows the {system} setting.",
                                             system="macOS" if is_mac() else "Windows"))
        self.theme = Segmented([(t("System"), "system"), (t("Light"), "light"), (t("Dark"), "dark")],
                               settings.get("theme", "system"))
        self.theme.changed.connect(self._set_theme)
        look.body.addWidget(self.theme)
        lay.addWidget(look)

        # Language
        language = Card("Language · שפה", None, t("The app's language. Changing it restarts the app."))
        self.language = Segmented(LANGUAGES, LANG)
        self.language.changed.connect(self._set_language)
        self.language_note = label("", tone="muted", wrap=True)
        language.body.addLayout(row(self.language, self.language_note, None, spacing=12))
        lay.addWidget(language)

        # Cluster
        cluster = Card(t("Transcription cluster"),
                       t('Transcribe runs Whisper on a Slurm GPU cluster you reach with ssh and a key (no password '
                         'prompts). <a href="{url}">How to set it up</a>.', url=f"{REPO_URL}#setting-up-your-cluster"))
        cluster.body.itemAt(1).widget().setOpenExternalLinks(True)
        saved = Cluster.load()
        self.fields: dict[str, QLineEdit] = {}
        for title, rows in ((t("Connection"), CONNECTION), (t("Jobs"), JOBS)):
            cluster.body.addSpacing(4)
            cluster.body.addWidget(label(title, "big"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(12)
            for i, (name, attr, hint, optional) in enumerate(rows):
                edit = QLineEdit(getattr(saved, attr))
                edit.setPlaceholderText(t("Optional") if optional else "")
                self.fields[attr] = edit
                if attr == "key":
                    widget = row(edit, button(t("Browse…"), on_click=self._browse_key))
                else:
                    widget = edit
                grid.addLayout(field(t(name), widget, t(hint)), i // 2, i % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            cluster.body.addLayout(grid)
        cluster.body.addSpacing(4)
        self.c_save = button(t("Save"), "primary", self._save_cluster)
        self.c_test = button(t("Test connection"), on_click=self._test_cluster)
        self.c_setup = button(t("Set up cluster…"), on_click=self._set_up)
        cluster.body.addLayout(row(self.c_save, self.c_test, self.c_setup, None))
        self.c_banner = Banner()
        cluster.body.addWidget(self.c_banner)
        lay.addWidget(cluster)

        # Updates and About
        updates = getattr(state, "updates", None) or Updates(auto=False)
        lay.addWidget(UpdatesCard(updates))
        about = Card(t("About"))
        about.body.addLayout(row(button(t("Open data folder"), on_click=lambda: open_path(data_dir())),
                                 button(t("Project page"), "link", lambda: open_path(REPO_URL)), None))
        lay.addWidget(about)
        lay.addStretch(1)

        self.setup_status = _Status()
        self.setup_status.text.connect(lambda t: self.c_banner.show_message("info", t))
        state.key_changed.connect(self._key_state)
        self._key_state()

    # -- API key ------------------------------------------------------------------------------------------
    def _key_state(self) -> None:
        if os.environ.get("ANTHROPIC_API_KEY"):
            text = t("Using ANTHROPIC_API_KEY from the environment (.env or the shell).")
        elif api_key.stored():
            text = t("A key is saved.")
        else:
            text = t("No key yet. Summaries need one.")
        self.key_state.setText(text)
        self.key_test.setEnabled(bool(api_key.get()))
        self.key_remove.setEnabled(bool(api_key.stored()))

    def _show_key(self, text: str, tone: str) -> None:
        self.key_result.setText(text)
        theme.restyle(self.key_result, tone=tone)

    def _save_key(self) -> None:
        key = self.key.text().strip()
        if not key:
            return
        self.key_save.setEnabled(False)
        self._show_key(t("Checking the key…"), "muted")

        def done(result) -> None:
            self.key_save.setEnabled(True)
            ok, msg = result if isinstance(result, tuple) else (False, str(result))
            if ok:
                try:
                    api_key.save(key)
                    self.key.clear()
                    msg = t("Saved.") + " " + msg
                except Exception as e:  # noqa: BLE001
                    ok, msg = False, str(e)
            self._show_key(msg, "success" if ok else "danger")
            self.state.key_changed.emit()

        in_thread(lambda: api_key.check(key), done)

    def _test_key(self) -> None:
        self._show_key(t("Checking the key…"), "muted")
        in_thread(lambda: api_key.check(api_key.get()),
                  lambda r: self._show_key(*((r[1], "success" if r[0] else "danger") if isinstance(r, tuple)
                                             else (str(r), "danger"))))

    def _remove_key(self) -> None:
        if QMessageBox.question(self, t("Remove key"), t("Remove the saved API key from this computer?")) == QMessageBox.Yes:
            api_key.delete()
            self._show_key(t("Removed."), "muted")
            self.state.key_changed.emit()

    # -- appearance ---------------------------------------------------------------------------------------
    def _set_theme(self, mode: str) -> None:
        settings.save(theme=mode)
        theme.apply(QApplication.instance(), mode)

    # -- language -----------------------------------------------------------------------------------------
    def _set_language(self, lang: str) -> None:
        """Saved, then the app restarts in it (the texts are read once, at startup). While a summary or a
        transcription runs, the restart waits: the language applies the next time the app starts."""
        settings.save(language=lang)
        if lang == LANG:
            self.language_note.setText("")
            return
        busy = getattr(self.state, "busy", lambda: None)()
        if busy:
            self.language_note.setText(t("Applies the next time the app starts (a run is going now)."))
            return
        try:
            updater.restart_from_source()
        except OSError as e:
            self.language_note.setText(t("Restart the app to switch: {error}", error=e))
            return
        quit = getattr(self.state, "quit_app", None)
        if quit:
            quit()

    # -- cluster ------------------------------------------------------------------------------------------
    def _cluster(self) -> Cluster:
        return Cluster(**{f.name: self.fields[f.name].text().strip() for f in fields(Cluster)})

    def _browse_key(self) -> None:
        start = os.path.expanduser("~/.ssh")
        path, _ = QFileDialog.getOpenFileName(self, t("Choose your private key"), start if os.path.isdir(start) else "")
        if path:
            self.fields["key"].setText(os.path.normpath(path))

    def _valid(self) -> Cluster | None:
        cluster = self._cluster()
        if problems := cluster.problems():
            self.c_banner.show_message("error", "\n".join(problems))
            return None
        return cluster

    def _save_cluster(self) -> None:
        if cluster := self._valid():
            cluster.save()
            self.c_banner.show_message("success", t("Saved."))

    def _busy(self, on: bool) -> None:
        for b in (self.c_test, self.c_setup):
            b.setEnabled(not on)

    def _report(self, result, save: bool = False) -> None:
        self._busy(False)
        ok, msg = result if isinstance(result, tuple) else (False, str(result))
        if ok and save:
            self._cluster().save()
            msg += " " + t("Settings saved.")
        self.c_banner.show_message("success" if ok else "error", msg)

    def _test_cluster(self) -> None:
        if not (cluster := self._valid()):
            return
        if missing := missing_tools():
            self.c_banner.show_message("error", "\n".join(missing))
            return
        self._busy(True)
        self.c_banner.show_message("info", t("Connecting…"))
        in_thread(lambda: check_cluster(cluster), self._report)

    def _set_up(self) -> None:
        if not (cluster := self._valid()):
            return
        if missing := missing_tools():
            self.c_banner.show_message("error", "\n".join(missing))
            return
        if QMessageBox.question(
                self, t("Set up cluster"),
                t("This copies the app's cluster code into {folder} on {host} (replacing the scripts there, not your "
                  "results), then runs setup.sh there: it makes the Python env with conda and downloads the Whisper "
                  "model (~3 GB).\n\nThe first time takes 10-30 minutes. It keeps running on the cluster if you close "
                  "the app; press Set up cluster again to watch it.", folder=cluster.folder, host=cluster.host),
                QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self._busy(True)
        self.c_banner.show_message("info", t("Connecting…"))
        in_thread(lambda: set_up_cluster(cluster, self.setup_status.text.emit, lambda: self.closing),
                  lambda r: self._report(r, save=True))

    def busy(self) -> bool:
        return False

    def shutdown(self) -> None:
        self.closing = True
