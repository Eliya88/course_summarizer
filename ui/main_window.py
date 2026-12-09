"""The window: a sidebar with the pages, a header with the page's title and the courses folder, and the page."""
from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from src import __version__, build_info, settings
from src.paths import FROZEN, is_mac, resource

from . import theme
from .i18n import hebrew, t
from .costs_page import CostsPage
from .settings_page import SettingsPage
from .state import AppState
from .summary_page import SummaryPage
from .transcribe_page import TranscribePage
from .updates import UpdateBanner, Updates, nav_badge, quit_app
from .widgets import button, label

NAV = [("summarize", t("Summarize"), ""), ("transcribe", t("Transcribe"), ""), ("costs", t("Costs"), ""), ("settings", t("Settings"), "")]
MAX_WIDTH = 900


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Course Summarizer")
        self.setMinimumSize(900, 620)
        self.state = AppState()
        self.state.notify = self.notify
        self.state.navigate.connect(self.go)
        self.updates = Updates(busy=self._busy_reason, quit_app=lambda: quit_app(self))
        self.state.updates = self.updates
        self.state.busy = self._busy_reason  # Settings asks before restarting in another language
        self.state.quit_app = lambda: quit_app(self)

        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._sidebar())

        content = QWidget()
        content.setObjectName("Content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        # Over every page: master has something new (ui/updates.py).
        banner_row = QHBoxLayout()
        banner_row.setContentsMargins(36, 20, 36, 0)
        self.update_banner = UpdateBanner(self.updates)
        self.update_banner.setMaximumWidth(MAX_WIDTH - 72)
        banner_row.addWidget(self.update_banner, 1)
        banner_row.addStretch(0)
        cl.addLayout(banner_row)
        self.stack = QStackedWidget()
        cl.addWidget(self.stack)
        outer.addWidget(content, 1)
        self.setCentralWidget(root)

        self.pages = {p.name: p for p in (SummaryPage(self.state), TranscribePage(self.state), CostsPage(self.state),
                                                 SettingsPage(self.state))}
        for page in self.pages.values():
            self.stack.addWidget(self._frame(page))

        self.tray: QSystemTrayIcon | None = None
        self.quitting = False  # set when the app is really quitting, not just the window closing
        # On a Mac the app lives in the menu bar (ui/menubar.py): closing the window hides it.
        self.menubar = None
        if is_mac() and QSystemTrayIcon.isSystemTrayAvailable():
            from .menubar import MenuBar
            self.menubar = MenuBar(self)
            self.tray = self.menubar.tray
            self.tray.messageClicked.connect(lambda: self.show_page(None))
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._run_current)
        if changed := settings.get("updated_with"):  # an automatic update just restarted the app
            settings.save(updated_with=None)
            QTimer.singleShot(1500, lambda: self.notify(t("Course Summarizer was updated"), "  ·  ".join(changed[:3])))
        self._restore()
        self.go(settings.get("page", "summarize"))

    # -- layout -------------------------------------------------------------------------------------------
    def _sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Sidebar")
        bar.setFixedWidth(236)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(resource("assets/icon/app.png"))).scaled(
            30 * self.devicePixelRatio(), 30 * self.devicePixelRatio(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.pixmap().setDevicePixelRatio(self.devicePixelRatio())
        name = QLabel("Course Summarizer")
        name.setObjectName("AppName")
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(logo)
        head.addWidget(name, 1)
        lay.addLayout(head)
        lay.addSpacing(22)
        self.nav: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        for key, text, icon in NAV:
            b = QPushButton("  " + text)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            group.addButton(b)
            self.nav[key] = b
            if key == "settings":
                lay.addStretch(1)
                # A small pill on Settings while an update waits; Settings holds the Updates card.
                inside = QHBoxLayout(b)
                inside.setContentsMargins(10, 0, 10, 0)
                inside.addStretch(1)
                self.badge = nav_badge()
                self.badge.hide()
                inside.addWidget(self.badge)
                self.updates.changed.connect(lambda: self.badge.setVisible(self.updates.has_update))
            lay.addWidget(b)
        self._paint_nav()
        theme.notifier.changed.connect(self._paint_nav)
        version = QLabel(t("Version {version}", version=__version__))
        if FROZEN and build_info.commit():
            version.setText(t("Version {version}", version=__version__) + f"  ·  {build_info.commit()[:7]}")
        version.setObjectName("Version")
        lay.addSpacing(8)
        lay.addWidget(version)
        return bar

    def _paint_nav(self) -> None:
        for key, _, icon in NAV:
            b = self.nav[key]
            b.setIcon(theme.glyph(icon, theme.T["accent" if b.isChecked() else "muted"], 16))

    def _frame(self, page: QWidget) -> QScrollArea:
        """The page under its header, centered and no wider than MAX_WIDTH, scrolling when tall."""
        inner = QWidget()
        inner.setObjectName("Page")
        inner.setMaximumWidth(MAX_WIDTH)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(20)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(label(page.title, "h1"))
        titles.addWidget(label(page.subtitle, "sub", wrap=True))
        header.addLayout(titles, 1)
        if page.name not in ("settings", "costs"):
            header.addWidget(self._folder_chip(), 0, Qt.AlignTop)
        lay.addLayout(header)
        lay.addWidget(page)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(inner, 1)
        hl.addStretch(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        return scroll

    def _folder_chip(self) -> QWidget:
        chip = QFrame()
        chip.setObjectName("FolderChip")
        lay = QHBoxLayout(chip)
        lay.setContentsMargins(12, 6, 6, 6)
        lay.setSpacing(8)
        icon = QLabel()
        lay.addWidget(icon)
        text = label("", tone="muted")
        text.setMaximumWidth(260)
        lay.addWidget(text)
        lay.addWidget(button(t("Change"), "link", lambda: self.state.choose_base(self)))

        def refresh(*_) -> None:
            path = self.state.base
            text.setText(text.fontMetrics().elidedText(path or t("No courses folder"), Qt.ElideMiddle, 260))
            text.setToolTip(path)
            icon.setPixmap(theme.glyph("", theme.T["muted"], 16).pixmap(16, 16))

        refresh()
        self.state.base_changed.connect(refresh)
        theme.notifier.changed.connect(refresh)
        return chip

    # -- behavior -----------------------------------------------------------------------------------------
    def show_page(self, name: str | None) -> None:
        """Opens the window (from the menu bar) at `name`, or at the page it was on."""
        if name:
            self.go(name)
        if self.menubar:
            from . import macos
            macos.show_in_dock(True)
            macos.bring_to_front()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_from_menu(self) -> None:
        quit_app(self)

    def go(self, name: str) -> None:
        if name not in self.pages:
            name = "summarize"
        self.stack.setCurrentIndex(list(self.pages).index(name))
        self.nav[name].setChecked(True)
        self._paint_nav()
        settings.save(page=name)

    def _busy_reason(self) -> str | None:
        """Why an update (which restarts the app) can't run now, or None."""
        if self.pages["summarize"].busy():
            return t("You can update once the summary is done.")
        if self.pages["transcribe"].busy():
            return t("You can update once the transcription is done.")
        return None

    def _run_current(self) -> None:
        page = self.pages[list(self.pages)[self.stack.currentIndex()]]
        if hasattr(page, "start"):
            page.start()

    def notify(self, title: str, text: str) -> None:
        """Flash the taskbar button, and show a Windows notification if the app isn't in front."""
        QApplication.alert(self)
        if self.isActiveWindow() or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray.messageClicked.connect(lambda: (self.showNormal(), self.activateWindow()))
        self.tray.show()
        self.tray.showMessage(title, text, QSystemTrayIcon.Information, 8000)
        if not self.menubar:  # the Mac's menu bar icon stays; Windows' notification icon goes again
            QTimer.singleShot(15000, self.tray.hide)

    def _restore(self) -> None:
        geometry = settings.get("geometry")
        if not (geometry and self.restoreGeometry(QByteArray.fromBase64(geometry.encode()))):
            self.resize(1060, 760)
            screen = self.screen().availableGeometry()
            self.move(screen.center() - self.rect().center())

    def closeEvent(self, event) -> None:
        if self.menubar and not self.quitting:
            # Mac: the window goes away, the app (and any run) carries on in the menu bar.
            settings.save(geometry=bytes(self.saveGeometry().toBase64()).decode())
            event.ignore()
            self.hide()
            from . import macos
            macos.show_in_dock(False)
            return
        if any(p.busy() for p in self.pages.values()) and QMessageBox.question(
                self, "Course Summarizer", t("A run is in progress. Stop it and quit?")) != QMessageBox.Yes:
            event.ignore()
            self.quitting = False
            return
        for p in self.pages.values():
            p.shutdown()
        settings.save(geometry=bytes(self.saveGeometry().toBase64()).decode())
        event.accept()


def window_icon() -> QIcon:
    return QIcon(str(resource("assets/icon/app.ico")))


def launch() -> None:
    import sys
    for stream in ("stdout", "stderr"):  # a windowed exe has none; a stray print mustn't crash it
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
    if sys.platform == "win32":
        import ctypes
        # its own taskbar group and icon, not python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CourseSummarizer.App")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Course Summarizer")
    app.setOrganizationName("Course Summarizer")
    app.setStyle("Fusion")
    app.setFont(theme.ui_font())
    if hebrew():  # Settings > Language: the whole window mirrors, the sidebar on the right
        app.setLayoutDirection(Qt.RightToLeft)
    app.setWindowIcon(window_icon())
    theme.apply(app, settings.get("theme", "system"))
    app.styleHints().colorSchemeChanged.connect(lambda _: theme.apply(app, settings.get("theme", "system")))
    os.environ.setdefault("PYTHONUTF8", "1")
    win = MainWindow()
    if win.menubar:
        # A menu bar app: it keeps running with no window open. Started hidden after an update.
        app.setQuitOnLastWindowClosed(False)
        if os.environ.pop("COURSE_SUMMARIZER_START_HIDDEN", ""):
            from . import macos
            macos.show_in_dock(False)
        else:
            # Once the event loop runs: shown before macOS has finished launching the app, the window
            # comes up minimized.
            QTimer.singleShot(0, lambda: win.show_page(None))
        # Opening the app again (Finder, Spotlight) while it runs brings its window back.
        app.applicationStateChanged.connect(
            lambda st: st == Qt.ApplicationActive and not win.isVisible() and not win.menubar.menu.isVisible()
            and win.show_page(None))
    else:
        win.show()
    sys.exit(app.exec())
