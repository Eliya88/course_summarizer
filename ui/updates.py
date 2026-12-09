"""Updating straight from master: the check (20 s after start, then every 3 hours, or Check now in Settings),
the banner shown when master has something new, and the Updates card in Settings. The decision itself is
src/updater.py's; the installed app installs the master-latest build, a source checkout pulls master."""
from __future__ import annotations

import html
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

from src import __version__, build_info, updater
from src import settings
from src.paths import FROZEN

from .i18n import t, tx
from .state import in_thread
from .widgets import Card, ToggleRow, button, label, row

FIRST_CHECK_MS = 20_000
EVERY_MS = 3 * 3600 * 1000


class Updates(QObject):
    """state: idle, checking, uptodate, available, local, nobuild, offline, updating, failed."""
    changed = Signal()
    _step = Signal(str)

    def __init__(self, busy=lambda: None, quit_app=lambda: None, auto: bool = True) -> None:
        super().__init__()
        self.busy = busy  # () -> why an update can't run now ("A summary is running"), or None
        self.quit_app = quit_app  # closes the window and quits; returns False if the user kept it open
        self.state, self.step, self.error = "idle", "", ""
        self.result: updater.UpdateCheck | None = None
        self.last_checked: float | None = None
        self.commit = ""
        self._step.connect(self._set_step)
        if auto:
            QTimer.singleShot(FIRST_CHECK_MS, self.check)
            self.timer = QTimer(self)
            self.timer.setInterval(EVERY_MS)
            self.timer.timeout.connect(self.check)
            self.timer.start()

    @property
    def changes(self) -> list[updater.Change]:
        return self.result.changes if self.result else []

    @property
    def has_update(self) -> bool:
        return self.state in ("available", "failed") and bool(self.changes)

    def _set(self, state: str) -> None:
        self.state = state
        self.changed.emit()

    def _set_step(self, text: str) -> None:
        self.step = text
        self.changed.emit()

    def check(self) -> None:
        if self.state in ("checking", "updating"):
            return
        self.error = ""
        self._set("checking")

        def work() -> updater.UpdateCheck:
            self.commit = build_info.commit()
            return updater.check_for_update(self.commit, from_source=not FROZEN)

        in_thread(work, self._checked)

    def _checked(self, result) -> None:
        self.last_checked = time.time()
        if isinstance(result, Exception):
            # Offline or GitHub unreachable: say so quietly in Settings, try again later. Keep what was found.
            self.error = t("Couldn't check for updates (no connection to GitHub?).")
            self._set("offline")
            return
        self.result = result
        self._set(result.state)
        if result.state == "available" and self.automatic:
            self._install_when_idle()

    @property
    def automatic(self) -> bool:
        """Install updates as soon as nothing is running (Settings > Updates). On by default only in the
        Mac app; elsewhere (the Windows installer, a source checkout) the user picks when, unless they
        turn this on."""
        return bool(settings.get("auto_update", updater.mac_app_clone()))

    def _install_when_idle(self) -> None:
        if self.state != "available" or not self.automatic:
            return
        if self.busy():  # a summary or a transcription is running: try again in a minute
            QTimer.singleShot(60_000, self._install_when_idle)
            return
        # Read back after the restart, for the "what changed" notification.
        settings.save(updated_with=[c.title for c in self.changes][:5])
        self.apply()

    def apply(self) -> None:
        if self.state not in ("available", "failed") or not self.result or self.busy():
            return
        self.error = ""
        self.step = t("Starting…")
        self._set("updating")
        if FROZEN:
            release, last = self.result.release, [-1]

            def progress(done: int, total: int) -> None:
                pct = done * 100 // total if total else -1
                if pct != last[0]:
                    last[0] = pct
                    self._step.emit(t("Downloading the new version… {pct}% of {mb} MB", pct=pct, mb=f"{total / 1e6:.0f}")
                                    if total else t("Downloading the new version… {mb} MB", mb=f"{done / 1e6:.0f}"))

            in_thread(lambda: updater.download_installer(release, progress), self._downloaded)
        else:
            in_thread(lambda: updater.update_source(self._step.emit), self._pulled)

    def _fail(self, error) -> None:
        self.error = t("The update failed; the app is as it was.") + f" {error}"
        self._set("failed")

    def _downloaded(self, result) -> None:
        if isinstance(result, Exception):
            self._fail(result)
            return
        try:
            updater.run_installer(result)
        except OSError as e:
            self._fail(t("Couldn't start the installer: {error}", error=e))
            return
        self._set_step(t("Installing… the app will close and open again."))
        # If the window won't close (a run started meanwhile), the installer closes it itself.
        self.quit_app()

    def _pulled(self, result) -> None:
        if isinstance(result, Exception):
            self._fail(result)
            return
        self._set_step(t("Restarting…"))
        try:
            updater.restart_from_source(hidden=not any(w.isVisible() for w in QApplication.topLevelWidgets()
                                                       if w.isWindow() and w.windowTitle()))
        except OSError as e:
            self._fail(t("Updated, but couldn't restart: {error}. Start the app again yourself.", error=e))
            return
        self.quit_app()


def _changes_html(changes: list[updater.Change]) -> str:
    items = "".join(f"<li><b>{html.escape(c.title)}</b><br><span style='color:gray'>{html.escape(c.author)}"
                    f"{' • ' + updater.ago(c.date) if c.date else ''}</span></li>" for c in changes)
    return f"<ul style='margin-left:-20px'>{items}</ul>"


class UpdateBanner(Card):
    """Over every page while master has something new, while it installs, and when an update failed."""

    def __init__(self, updates: Updates) -> None:
        super().__init__()
        self.updates = updates
        self.title = label("", "big")
        self.toggle = button(t("What's new"), "link", self._toggle_list)
        self.body.addLayout(row(self.title, None, self.toggle))
        self.list = label("", wrap=True)
        self.list.setTextFormat(Qt.RichText)
        self.list.hide()
        self.body.addWidget(self.list)
        self.update_btn = button(t("Update now"), "primary", updates.apply)
        self.hint = label("", tone="muted", wrap=True)
        self.body.addLayout(row(self.update_btn, self.hint, None))
        self.error = label("", tone="danger", wrap=True)
        self.error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.addWidget(self.error)
        updates.changed.connect(self.refresh)
        # A summary or transcription may start or end at any time: keep the button's state current.
        self.poll = QTimer(self)
        self.poll.setInterval(1000)
        self.poll.timeout.connect(self._refresh_button)
        self.refresh()

    def _toggle_list(self) -> None:
        self.list.setVisible(not self.list.isVisible())

    def _refresh_button(self) -> None:
        why = self.updates.busy()
        self.update_btn.setEnabled(self.updates.state != "updating" and not why)
        if self.updates.state != "updating":
            self.hint.setText(why or (t("Takes about a minute; the app closes and opens again.") if FROZEN else
                                      t("Pulls master with git, updates the Python packages and restarts the app.")))

    def refresh(self) -> None:
        u = self.updates
        show = u.has_update or u.state == "updating"
        self.setVisible(show)
        self.poll.start() if show else self.poll.stop()
        if not show:
            return
        n = len(u.changes)
        self.title.setText(t("Updating: {step}", step=tx(u.step)) if u.state == "updating" else
                           t("Update available: 1 new change") if n == 1 else
                           t("Update available: {n} new changes", n=n))
        self.list.setText(_changes_html(u.changes))
        self.toggle.setVisible(bool(u.changes))
        self.update_btn.setVisible(u.state != "updating")
        self.update_btn.setText(t("Try again") if u.state == "failed" else t("Update now"))
        self.hint.setVisible(u.state != "updating")
        self.error.setText(u.error if u.state == "failed" else "")
        self.error.setVisible(u.state == "failed")
        self._refresh_button()


class UpdatesCard(Card):
    """The Updates part of Settings: which build this is, and a manual check."""

    def __init__(self, updates: Updates) -> None:
        super().__init__(t("Updates"), t("The app updates from master on GitHub: whatever Eliya or Omer merged "
                                         "there, once GitHub has built it.") + ("" if FROZEN else
                                         " " + t("Run from source, an update pulls master with git.")))
        self.updates = updates
        self.version = label("", "big")
        self.body.addWidget(self.version)
        self.check_btn = button(t("Check now"), on_click=updates.check)
        self.status = label("", wrap=True)
        self.when = label("", tone="muted")
        self.body.addLayout(row(self.check_btn, self.status, None, self.when))
        self.auto = ToggleRow(t("Install updates automatically"),
                              t("When something new is merged into master, the app installs it by itself as soon "
                                "as no summary or transcription is running, and tells you what changed."),
                              updates.automatic)
        self.auto.toggle.toggled.connect(lambda on: (settings.save(auto_update=on), on and updates.check()))
        self.body.addWidget(self.auto)
        updates.changed.connect(self.refresh)
        in_thread(build_info.describe, self._show_version)
        self.refresh()

    def _show_version(self, text) -> None:
        self.version.setText(f"Course Summarizer {__version__}  ·  " + t("build {build}", build=text if isinstance(text, str)
                                                                          else t("unknown")))

    def refresh(self) -> None:
        u = self.updates
        self.check_btn.setEnabled(u.state not in ("checking", "updating"))
        text, tone = {
            "idle": ("", "muted"),
            "checking": (t("Checking…"), "muted"),
            "uptodate": (t("✓ Up to date"), "success"),
            "available": (t("Update available: {n} new changes (see the top of the page)", n=len(u.changes)), "accent"),
            "local": (t("Local build: it isn't on master's line on GitHub (it's newer, or from a branch), "
                        "so there's nothing to update to."), "muted"),
            "nobuild": (t("No new build to install yet. GitHub builds each change to master in about 15 minutes."),
                        "muted"),
            "offline": (u.error, "muted"),
            "updating": (t("Updating: {step}", step=tx(u.step)), "accent"),
            "failed": (u.error, "danger"),
        }[u.state]
        self.status.setText(text)
        from . import theme
        theme.restyle(self.status, tone=tone)
        if u.last_checked:
            self.when.setText(t("Checked") + " " + time.strftime("%H:%M", time.localtime(u.last_checked)))


def nav_badge() -> QWidget:
    """The small "Update" pill on the Settings button while an update waits."""
    pill = label(t("Update"), "badge")
    pill.setAlignment(Qt.AlignCenter)
    return pill


def quit_app(window: QWidget) -> bool:
    """Closes the window (which asks first if a run is going) and quits."""
    window.quitting = True  # on a Mac, closing the window would otherwise only hide it
    if window.close():
        QApplication.quit()
        return True
    return False
