"""The Settings page: API key, courses folder, appearance, the transcription cluster, and About."""
from __future__ import annotations

import os
from dataclasses import fields

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QGridLayout, QLineEdit, QMessageBox, QVBoxLayout, QWidget

from src import __version__, api_key, settings, updater
from src.paths import FROZEN, data_dir, is_mac, open_path
from src.transcribe import CONNECTION, JOBS, Cluster, check_cluster, missing_tools, set_up_cluster

from . import theme
from .state import AppState, in_thread
from .widgets import Banner, Card, PathField, Segmented, button, field, label, row

REPO_URL = updater.REPO_URL
KEYS_URL = "https://console.anthropic.com/settings/keys"


class _Status(QObject):
    text = Signal(str)


class SettingsPage(QWidget):
    name, title = "settings", "Settings"
    subtitle = "Saved on this computer only."

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.closing = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # API key
        key = Card("Anthropic API key", None, "Summaries are written by Claude, through your own Anthropic account: paste an API key here (it starts with sk-ant-). Save and test checks it with one tiny request. Add credit under Billing on console.anthropic.com.")
        self.key_state = label("", tone="muted", wrap=True)
        key.body.addWidget(self.key_state)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Paste a new key: sk-ant-…")
        self.key.returnPressed.connect(self._save_key)
        self.key_save = button("Save and test", "primary", self._save_key)
        self.key_test = button("Test", on_click=self._test_key)
        self.key_remove = button("Remove", on_click=self._remove_key)
        key.body.addLayout(row(self.key, self.key_save, self.key_test, self.key_remove))
        link = label(f'Keys are made at <a href="{KEYS_URL}">console.anthropic.com</a>. The app keeps yours in '
                     f"{api_key.STORE_NAME}.", "hint", wrap=True)
        link.setOpenExternalLinks(True)
        key.body.addWidget(link)
        self.key_result = label(wrap=True)
        key.body.addWidget(self.key_result)
        lay.addWidget(key)

        # Courses folder
        folder = Card("Courses folder", None, "The folder with one subfolder per course. Both Summarize and "
                                              "Transcribe pick their course from it.")
        self.base = PathField("folder", "Choose a folder")
        self.base.setText(state.base)
        self.base.picked.connect(state.set_base)
        self.base.edit.editingFinished.connect(lambda: os.path.isdir(self.base.text()) and state.set_base(self.base.text()))
        state.base_changed.connect(self.base.setText)
        folder.body.addWidget(self.base)
        lay.addWidget(folder)

        # Appearance
        look = Card("Appearance", None, "Light or dark colors. System follows the "
                                 f"{'macOS' if is_mac() else 'Windows'} setting.")
        self.theme = Segmented([("System", "system"), ("Light", "light"), ("Dark", "dark")],
                               settings.get("theme", "system"))
        self.theme.changed.connect(self._set_theme)
        look.body.addWidget(self.theme)
        lay.addWidget(look)

        # Cluster
        cluster = Card("Transcription cluster",
                       "Transcribe runs Whisper on a Slurm GPU cluster you reach with ssh and a key (no password "
                       f'prompts). <a href="{REPO_URL}#setting-up-your-cluster">How to set it up</a>.')
        cluster.body.itemAt(1).widget().setOpenExternalLinks(True)
        saved = Cluster.load()
        self.fields: dict[str, QLineEdit] = {}
        for title, rows in (("Connection", CONNECTION), ("Jobs", JOBS)):
            cluster.body.addSpacing(4)
            cluster.body.addWidget(label(title, "big"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(12)
            for i, (name, attr, hint, optional) in enumerate(rows):
                edit = QLineEdit(getattr(saved, attr))
                edit.setPlaceholderText("Optional" if optional else "")
                self.fields[attr] = edit
                if attr == "key":
                    widget = row(edit, button("Browse…", on_click=self._browse_key))
                else:
                    widget = edit
                grid.addLayout(field(name, widget, hint), i // 2, i % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            cluster.body.addLayout(grid)
        cluster.body.addSpacing(4)
        self.c_save = button("Save", "primary", self._save_cluster)
        self.c_test = button("Test connection", on_click=self._test_cluster)
        self.c_setup = button("Set up cluster…", on_click=self._set_up)
        cluster.body.addLayout(row(self.c_save, self.c_test, self.c_setup, None))
        self.c_banner = Banner()
        cluster.body.addWidget(self.c_banner)
        lay.addWidget(cluster)

        # About
        about = Card("About")
        about.body.addWidget(label(f"Course Summarizer {__version__}", "big"))
        self.update_btn = button("Check for updates", on_click=self._check_updates)
        self.install_btn = button("Install update", "primary", self._install_update)
        self.install_btn.hide()
        self.release: updater.Release | None = None
        about.body.addLayout(row(self.update_btn, self.install_btn,
                                 button("Open data folder", on_click=lambda: open_path(data_dir())),
                                 button("Project page", "link", lambda: open_path(REPO_URL)), None))
        self.update_result = label(wrap=True)
        self.update_result.setOpenExternalLinks(True)
        about.body.addWidget(self.update_result)
        lay.addWidget(about)
        lay.addStretch(1)

        self.download_status = _Status()
        self.download_status.text.connect(self.update_result.setText)
        self.setup_status = _Status()
        self.setup_status.text.connect(lambda t: self.c_banner.show_message("info", t))
        state.key_changed.connect(self._key_state)
        self._key_state()

    # -- API key ------------------------------------------------------------------------------------------
    def _key_state(self) -> None:
        if os.environ.get("ANTHROPIC_API_KEY"):
            text = "Using ANTHROPIC_API_KEY from the environment (.env or the shell)."
        elif api_key.stored():
            text = "A key is saved."
        else:
            text = "No key yet. Summaries need one."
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
        self._show_key("Checking the key…", "muted")

        def done(result) -> None:
            self.key_save.setEnabled(True)
            ok, msg = result if isinstance(result, tuple) else (False, str(result))
            if ok:
                try:
                    api_key.save(key)
                    self.key.clear()
                    msg = "Saved. " + msg
                except Exception as e:  # noqa: BLE001
                    ok, msg = False, str(e)
            self._show_key(msg, "success" if ok else "danger")
            self.state.key_changed.emit()

        in_thread(lambda: api_key.check(key), done)

    def _test_key(self) -> None:
        self._show_key("Checking the key…", "muted")
        in_thread(lambda: api_key.check(api_key.get()),
                  lambda r: self._show_key(*((r[1], "success" if r[0] else "danger") if isinstance(r, tuple)
                                             else (str(r), "danger"))))

    def _remove_key(self) -> None:
        if QMessageBox.question(self, "Remove key", "Remove the saved API key from this computer?") == QMessageBox.Yes:
            api_key.delete()
            self._show_key("Removed.", "muted")
            self.state.key_changed.emit()

    # -- appearance ---------------------------------------------------------------------------------------
    def _set_theme(self, mode: str) -> None:
        settings.save(theme=mode)
        theme.apply(QApplication.instance(), mode)

    # -- cluster ------------------------------------------------------------------------------------------
    def _cluster(self) -> Cluster:
        return Cluster(**{f.name: self.fields[f.name].text().strip() for f in fields(Cluster)})

    def _browse_key(self) -> None:
        start = os.path.expanduser("~/.ssh")
        path, _ = QFileDialog.getOpenFileName(self, "Choose your private key", start if os.path.isdir(start) else "")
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
            self.c_banner.show_message("success", "Saved.")

    def _busy(self, on: bool) -> None:
        for b in (self.c_test, self.c_setup):
            b.setEnabled(not on)

    def _report(self, result, save: bool = False) -> None:
        self._busy(False)
        ok, msg = result if isinstance(result, tuple) else (False, str(result))
        if ok and save:
            self._cluster().save()
            msg += " Settings saved."
        self.c_banner.show_message("success" if ok else "error", msg)

    def _test_cluster(self) -> None:
        if not (cluster := self._valid()):
            return
        if missing := missing_tools():
            self.c_banner.show_message("error", "\n".join(missing))
            return
        self._busy(True)
        self.c_banner.show_message("info", "Connecting…")
        in_thread(lambda: check_cluster(cluster), self._report)

    def _set_up(self) -> None:
        if not (cluster := self._valid()):
            return
        if missing := missing_tools():
            self.c_banner.show_message("error", "\n".join(missing))
            return
        if QMessageBox.question(
                self, "Set up cluster",
                f"This copies the app's cluster code into {cluster.folder} on {cluster.host} (replacing the scripts "
                "there, not your results), then runs setup.sh there: it makes the Python env with conda and downloads "
                "the Whisper model (~3 GB).\n\nThe first time takes 10-30 minutes. It keeps running on the cluster if "
                "you close the app; press Set up cluster again to watch it.",
                QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self._busy(True)
        self.c_banner.show_message("info", "Connecting…")
        in_thread(lambda: set_up_cluster(cluster, self.setup_status.text.emit, lambda: self.closing),
                  lambda r: self._report(r, save=True))

    # -- about --------------------------------------------------------------------------------------------
    def _check_updates(self) -> None:
        self.update_btn.setEnabled(False)
        self.install_btn.hide()
        self.update_result.setText("Checking…")

        def done(result) -> None:
            self.update_btn.setEnabled(True)
            if not isinstance(result, updater.Release):
                self.update_result.setText("Couldn't check: no release found, or no internet connection.")
            elif updater.version_tuple(result.tag) > updater.version_tuple(__version__):
                self.release = result
                # Run from source, there's no installed app to replace: only the link.
                if FROZEN and result.installer_url:
                    self.install_btn.show()
                    self.update_result.setText(f'Version {result.version} is out. '
                                               f'<a href="{result.page}">What\'s new</a>.')
                else:
                    self.update_result.setText(f'Version {result.version} is out. '
                                               f'<a href="{result.page}">Download it</a>.')
            else:
                self.update_result.setText("You have the latest version.")

        in_thread(updater.latest_release, done)

    def _install_update(self) -> None:
        release, win = self.release, self.window()
        if release is None:
            return
        if any(p.busy() for p in getattr(win, "pages", {}).values()):
            QMessageBox.information(self, "Install update", "A run is in progress. Install the update when it's done.")
            return
        # The button itself is the go-ahead: no second "are you sure".
        self.update_btn.setEnabled(False)
        self.install_btn.setEnabled(False)
        last = [-1]

        def progress(done: int, total: int) -> None:
            pct = done * 100 // total if total else -1
            if pct != last[0]:
                last[0] = pct
                self.download_status.text.emit(f"Downloading… {pct}% of {total / 1e6:.0f} MB" if total
                                               else f"Downloading… {done / 1e6:.0f} MB")

        def done(result) -> None:
            self.update_btn.setEnabled(True)
            self.install_btn.setEnabled(True)
            if isinstance(result, Exception):
                self.update_result.setText(f'Couldn\'t download the update: {result} '
                                           f'<a href="{release.page}">Download it yourself</a>.')
                return
            try:
                updater.run_installer(result)
            except OSError as e:
                self.update_result.setText(f"Couldn't start the installer: {e}")
                return
            if is_mac():
                # The .dmg is open in Finder: the user drags the new app over the old one.
                self.update_result.setText("Drag Course Summarizer onto Applications and choose Replace, "
                                           "then open it again.")
            else:
                self.update_result.setText("Installing… the app will close and open again.")
            # If the window won't close (a run started meanwhile), the installer closes it itself.
            if win.close():
                QApplication.quit()

        in_thread(lambda: updater.download_installer(release, progress, lambda: self.closing), done)

    def busy(self) -> bool:
        return False

    def shutdown(self) -> None:
        self.closing = True
