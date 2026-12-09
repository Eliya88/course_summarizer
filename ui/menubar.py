"""The menu bar icon on a Mac: the app keeps running there when its window is closed.

The menu shows what's going on (a summary's progress, a transcription, an update), opens the window
at any page, and quits. The window and the menu are one app: the same process and the same state."""
from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .i18n import t, tx


def cap_icon() -> QIcon:
    """A graduation cap, drawn as a template image so macOS tints it like the other menu bar icons.

    Qt fits the image to the menu bar's height (20pt) and keeps its width, so it's cropped close
    around the cap: the cap is then about 16pt tall, the size of the system's own icons."""
    pm = QPixmap(48, 40)  # 2x pixels
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(-1.2, -4.1)  # the drawing below spans x 2-42, y 7-35: centre it, 32px tall
    p.scale(32 / 28, 32 / 28)
    p.setPen(Qt.NoPen)
    p.setBrush(Qt.black)
    board = QPainterPath()  # the flat top, seen at an angle
    board.moveTo(QPointF(22, 7))
    board.lineTo(QPointF(42, 16))
    board.lineTo(QPointF(22, 25))
    board.lineTo(QPointF(2, 16))
    board.closeSubpath()
    p.drawPath(board)
    cap = QPainterPath()  # the cap under it
    cap.moveTo(QPointF(11, 21))
    cap.lineTo(QPointF(11, 30))
    cap.cubicTo(QPointF(16, 36), QPointF(28, 36), QPointF(33, 30))
    cap.lineTo(QPointF(33, 21))
    cap.lineTo(QPointF(22, 26))
    cap.closeSubpath()
    p.drawPath(cap)
    p.drawRect(QRectF(37.5, 17, 2.5, 13))  # the tassel's cord
    p.drawEllipse(QPointF(38.75, 32), 2.6, 2.6)
    p.end()
    icon = QIcon(pm)
    icon.setIsMask(True)
    return icon


class MenuBar(QObject):
    PAGES = (("summarize", t("Summarize…")), ("transcribe", t("Transcribe…")), ("costs", t("Costs")),
             ("settings", t("Settings…")))

    def __init__(self, window) -> None:
        super().__init__(window)
        self.win = window
        from . import macos
        macos.prefer_menu_bar_spot()  # before the icon exists: macOS reads it when placing the icon
        self.tray = QSystemTrayIcon(cap_icon(), window)
        self.tray.setToolTip("Course Summarizer")
        menu = QMenu()
        self.status = menu.addAction(t("Ready"))
        self.status.setEnabled(False)
        self.update_action = menu.addAction(t("Install the update now"), self._install_update)
        self.update_action.setVisible(False)
        menu.addSeparator()
        menu.addAction(t("Open Course Summarizer"), lambda: window.show_page(None))
        for key, title in self.PAGES:
            menu.addAction(title, lambda k=key: window.show_page(k))
        menu.addSeparator()
        quit_action = QAction(t("Quit Course Summarizer"), menu)
        quit_action.triggered.connect(window.quit_from_menu)
        menu.addAction(quit_action)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.show()
        window.updates.changed.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def _install_update(self) -> None:
        if not self.win.updates.busy():
            self.win.updates.apply()

    def status_text(self) -> str:
        """One line: what the app is doing now."""
        pages, updates = self.win.pages, self.win.updates
        summary = pages.get("summarize")
        if updates.state == "updating":
            return t("Updating: {step}", step=tx(updates.step))
        if summary is not None and summary.busy():
            tracker = getattr(summary, "tracker", None)
            pct = int(tracker.value() * 100) if tracker else 0
            what = f"  ·  {tx(tracker.label)}" if tracker and tracker.label else ""
            return t("Summarizing {pct}%", pct=pct) + what
        transcribe = pages.get("transcribe")
        if transcribe is not None and transcribe.busy():
            return t("Transcribing on the cluster…")
        if updates.has_update:
            return t("Update available: {n} new changes", n=len(updates.changes))
        return t("Ready")

    def refresh(self) -> None:
        text = self.status_text()
        self.status.setText(text)
        self.tray.setToolTip(f"Course Summarizer  ·  {text}")
        self.update_action.setVisible(self.win.updates.has_update and self.win.updates.state != "updating")
        self.update_action.setEnabled(not self.win.updates.busy())
