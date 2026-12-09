"""Building blocks the pages share: cards, labels, a toggle switch, a segmented control,
path pickers, inline banners and the run panel."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Property, QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QProgressBar, QPushButton, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from . import theme
from .i18n import t


def label(text: str = "", role: str | None = None, wrap: bool = False, tone: str | None = None) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    if tone:
        w.setProperty("tone", tone)
    if wrap:
        w.setWordWrap(True)
    return w


def button(text: str, kind: str | None = None, on_click: Callable | None = None, icon: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if on_click:
        b.clicked.connect(on_click)
    if icon:
        color = "on_accent" if kind == "primary" else "accent" if kind == "link" else "text"
        b.setIcon(theme.glyph(icon, theme.T[color]))
        theme.notifier.changed.connect(lambda: b.setIcon(theme.glyph(icon, theme.T[color])))
    b.setCursor(Qt.PointingHandCursor)
    return b


def row(*widgets, spacing: int = 8, stretch_at: int | None = None) -> QHBoxLayout:
    """Widgets side by side; a None in the list is a stretch."""
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QHBoxLayout | QVBoxLayout):
            lay.addLayout(w)
        else:
            lay.addWidget(w)
    return lay


class InfoBadge(QLabel):
    """A small circled "!" that explains what a row is and what to put there. The help opens as
    soon as the mouse is on it, and on a click, rather than waiting for Qt's tooltip delay."""

    def __init__(self, text: str) -> None:
        super().__init__("!")
        self.setProperty("role", "info")
        self.setAlignment(Qt.AlignCenter)
        self.setFixedSize(16, 16)
        self.setCursor(Qt.WhatsThisCursor)
        # Rich text, so Qt wraps it instead of drawing one very long line.
        self.help = f"<p style='white-space:pre-wrap'>{text}</p>"
        self.setToolTip(self.help)

    def show_help(self) -> None:
        QToolTip.showText(self.mapToGlobal(QPoint(self.width(), self.height())), self.help, self, QRect(), 30000)

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self.show_help()

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        QToolTip.hideText()

    def mousePressEvent(self, e) -> None:
        e.accept()  # a click is for the help, not for the row it's in (a ToggleRow flips on click)
        self.show_help()

    def mouseReleaseEvent(self, e) -> None:
        e.accept()


def info_badge(text: str) -> InfoBadge:
    return InfoBadge(text)


def titled(title: QLabel, info: str | None) -> QHBoxLayout | QLabel:
    """The title, with its (!) after it when there's help text."""
    return row(title, info_badge(info), None, spacing=6) if info else title


class Card(QFrame):
    """A white rounded panel with an optional title, (!) help and hint; add content to .body.
    The hint stays visible under the title (it may hold links, which a tooltip can't)."""

    def __init__(self, title: str | None = None, hint: str | None = None, info: str | None = None) -> None:
        super().__init__()
        self.setProperty("card", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 16, 20, 18)
        self.body.setSpacing(10)
        if title:
            t = titled(label(title, "section"), info)
            self.body.addLayout(t) if isinstance(t, QHBoxLayout) else self.body.addWidget(t)
        if hint:
            self.hint = label(hint, "hint", wrap=True)
            self.body.addWidget(self.hint)
            self.body.addSpacing(2)


def field(title: str, widget: QWidget | QHBoxLayout, info: str | None = None) -> QVBoxLayout:
    """A small caps label, with its (!) help, over an input."""
    lay = QVBoxLayout()
    lay.setSpacing(4)
    t = titled(label(title.upper(), "field"), info)
    lay.addLayout(t) if isinstance(t, QHBoxLayout) else lay.addWidget(t)
    lay.addLayout(widget) if isinstance(widget, QHBoxLayout) else lay.addWidget(widget)
    return lay


def divider() -> QFrame:
    d = QFrame()
    d.setProperty("divider", True)
    return d


class Toggle(QAbstractButton):
    """An on/off switch."""

    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(40, 22)
        self._pos = 1.0 if checked else 0.0
        # Not "pos": that's QWidget's own position, so animating it moved the whole switch.
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._slide)
        theme.notifier.changed.connect(self.update)

    def _slide(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get_pos(self) -> float:
        return self._pos

    def _set_pos(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, _get_pos, _set_pos)

    def sizeHint(self) -> QSize:
        return QSize(40, 22)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QColor(theme.T["track"])
        on = QColor(theme.T["accent"])
        mix = QColor(int(track.red() + (on.red() - track.red()) * self._pos),
                     int(track.green() + (on.green() - track.green()) * self._pos),
                     int(track.blue() + (on.blue() - track.blue()) * self._pos))
        if not self.isEnabled():
            mix.setAlpha(110)
        p.setPen(Qt.NoPen)
        p.setBrush(mix)
        p.drawRoundedRect(QRectF(0, 0, 40, 22), 11, 11)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(3 + 18 * self._pos, 3, 16, 16))


class ToggleRow(QWidget):
    """A setting: title and its (!) help on the left, a switch on the right; clicking the text flips it too."""

    def __init__(self, title: str, info: str = "", checked: bool = False) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(16)
        self.title = label(title)
        self.title.setStyleSheet("font-weight: 600;")
        t = titled(self.title, info)
        lay.addLayout(t, 1) if isinstance(t, QHBoxLayout) else lay.addWidget(t, 1)
        self.toggle = Toggle(checked)
        lay.addWidget(self.toggle, 0, Qt.AlignVCenter)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e) -> None:
        if self.isEnabled() and e.button() == Qt.LeftButton:
            self.toggle.toggle()

    def isChecked(self) -> bool:
        return self.toggle.isChecked()

    def setChecked(self, on: bool) -> None:
        self.toggle.setChecked(on)


class Segmented(QWidget):
    """A row of joined buttons, one of them selected."""
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str | None = None) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for i, (text, val) in enumerate(options):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setProperty("seg", "first" if i == 0 else "last" if i == len(options) - 1 else "mid")
            self.group.addButton(b)
            self.buttons[val] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _=False, v=val: self.changed.emit(v))
        lay.addStretch(1)
        self.set_value(value or options[0][1])

    def value(self) -> str:
        return next(v for v, b in self.buttons.items() if b.isChecked())

    def set_value(self, value: str) -> None:
        if value in self.buttons:
            self.buttons[value].setChecked(True)


class PathField(QWidget):
    """A path box with a Browse button. kind: "folder", "pdf" or "file"."""
    picked = Signal(str)

    def __init__(self, kind: str = "folder", placeholder: str = "", start: Callable[[], str] | None = None) -> None:
        super().__init__()
        self.kind, self.start = kind, start
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        lay.addWidget(self.edit, 1)
        lay.addWidget(button(t("Browse…"), on_click=self._browse))

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, text: str) -> None:
        self.edit.setText(text)

    def _browse(self) -> None:
        start = self.text() or (self.start() if self.start else "")
        if start and not Path(start).is_dir():
            start = str(Path(start).parent)
        if self.kind == "folder":
            path = QFileDialog.getExistingDirectory(self, t("Choose a folder"), start)
        else:
            path, _ = QFileDialog.getOpenFileName(self, t("Choose a file"), start,
                                                  t("PDF files (*.pdf)") if self.kind == "pdf" else t("All files (*)"))
        if path:
            self.edit.setText(os.path.normpath(path))
            self.picked.emit(self.text())


class CourseCombo(QComboBox):
    """The courses (folders) under the courses folder, re-read each time the list opens."""

    def __init__(self, base: Callable[[], str], editable: bool = False) -> None:
        super().__init__()
        self.base = base
        self.setEditable(editable)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumContentsLength(18)
        self.refresh()

    def courses(self) -> list[str]:
        try:
            return sorted((d.name for d in Path(self.base()).iterdir()
                           if d.is_dir() and not d.name.startswith((".", "_"))), key=str.lower)
        except OSError:
            return []

    def refresh(self) -> None:
        current = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(self.courses())
        self.setCurrentIndex(self.findText(current)) if self.findText(current) >= 0 else (
            self.setEditText(current) if self.isEditable() else self.setCurrentIndex(-1))
        self.blockSignals(False)

    def showPopup(self) -> None:
        self.refresh()
        super().showPopup()

    def set_course(self, name: str) -> None:
        self.refresh()
        i = self.findText(name)
        if i >= 0:
            self.setCurrentIndex(i)
        elif self.isEditable():
            self.setEditText(name)


ICONS = {"info": "", "success": "", "warning": "", "error": ""}


class Banner(QFrame):
    """An inline message with optional action buttons, instead of a popup."""

    def __init__(self) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        self.text = label(wrap=True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.text.setOpenExternalLinks(True)
        lay.addWidget(self.text, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(4)
        lay.addLayout(self.actions)
        close = button("", "link", self.hide, icon="")
        close.setToolTip(t("Dismiss"))
        lay.addWidget(close, 0, Qt.AlignTop)
        self.kind = "info"
        theme.notifier.changed.connect(self._paint_icon)
        self.hide()

    def _paint_icon(self) -> None:
        tone = {"info": "accent", "success": "success", "warning": "warning", "error": "danger"}[self.kind]
        self.icon.setPixmap(theme.glyph(ICONS[self.kind], theme.T[tone], 18).pixmap(18, 18))

    def show_message(self, kind: str, text: str, actions: list[tuple[str, Callable]] = ()) -> None:
        self.kind = kind
        theme.restyle(self, banner=kind)
        self._paint_icon()
        self.text.setText(text)
        while self.actions.count():
            w = self.actions.takeAt(0).widget()
            w.deleteLater()
        for text_, fn in actions:
            self.actions.addWidget(button(text_, "link", fn))
        self.show()


class RunPanel(Card):
    """Run and Stop, a status line, and the progress bar with its stage and percent."""

    def __init__(self, run_text: str = "Run") -> None:
        super().__init__()
        self.run_btn = button(run_text, "primary", icon="")
        self.stop_btn = button(t("Stop"), icon="")
        self.stop_btn.setEnabled(False)
        self.status = label(t("Ready"), tone="muted")
        self.status.setStyleSheet("font-weight: 600;")
        self.extra = QHBoxLayout()
        self.extra.setSpacing(8)
        self.body.addLayout(row(self.run_btn, self.stop_btn, self.extra, None, self.status))
        self.body.addSpacing(4)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.body.addWidget(self.bar)
        self.stage = label("", tone="muted")
        self.percent = label("", "big")
        self.cost = label("", tone="muted")  # "Cost so far: $0.12" on the Summarize page
        self.body.addLayout(row(self.stage, None, self.cost, self.percent, spacing=16))
        self.banner = Banner()
        self.body.addWidget(self.banner)

    def set_status(self, text: str, tone: str = "muted") -> None:
        self.status.setText(text)
        theme.restyle(self.status, tone=tone)

    def set_progress(self, value: float | None, stage: str, state: str = "") -> None:
        if value is not None:
            self.bar.setValue(int(value * 1000))
            self.percent.setText(f"{int(value * 100)}%")
        self.stage.setText(stage)
        if self.bar.property("state") != state:
            theme.restyle(self.bar, state=state)

    def running(self, on: bool) -> None:
        self.run_btn.setEnabled(not on)
        self.stop_btn.setEnabled(on)
