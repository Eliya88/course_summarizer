"""Colors, fonts and the stylesheet: one light and one dark palette, following Windows unless
the user picks one in Settings. Widgets style themselves through Qt properties
(role=, kind=, card=, tone=, banner=) rather than their own colors."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPalette, QPen, QPixmap

LIGHT = dict(
    bg="#f5f6f8", surface="#ffffff", surface2="#f1f3f6", border="#e3e6eb", border_strong="#cfd4dc",
    text="#101828", muted="#5f6b7c", faint="#98a2b3",
    accent="#2563eb", accent_hover="#1d4ed8", accent_press="#1e40af", accent_soft="#e6eefd", on_accent="#ffffff",
    success="#15803d", success_soft="#e6f4ea", danger="#c62828", danger_soft="#fdecec",
    warning="#a15c07", warning_soft="#fdf3e1",
    sidebar="#eceff3", nav_hover="#e1e5eb", nav_active="#ffffff", track="#cfd4dc",
)
DARK = dict(
    bg="#111318", surface="#1a1d24", surface2="#21252e", border="#2a2f3a", border_strong="#3a404d",
    text="#e8eaef", muted="#9aa3b2", faint="#6b7383",
    accent="#4c8dff", accent_hover="#6aa0ff", accent_press="#3b7af0", accent_soft="#1c2b47", on_accent="#ffffff",
    success="#4ade80", success_soft="#16301f", danger="#f87171", danger_soft="#3a1c1f",
    warning="#fbbf24", warning_soft="#3a2e14",
    sidebar="#15181e", nav_hover="#1f232b", nav_active="#252a34", track="#3a404d",
)
T: dict[str, str] = dict(LIGHT)  # the palette in use; custom-painted widgets read it
DARK_MODE = False
ICON_FONTS = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]
# A Mac has no Segoe icon font: the same icons come from a bundled cut of Google's Material Icons
# (Apache 2.0, assets/fonts/MaterialIcons-LICENSE.txt), keyed by the Segoe code the UI asks for.
MATERIAL_FONT = "assets/fonts/MaterialIcons-subset.ttf"
SEGOE_TO_MATERIAL = {
    "": "",  # document: description
    "": "",  # microphone: mic
    "": "",  # settings
    "": "",  # folder
    "": "",  # folder open
    "": "",  # chevron down: expand_more
    "": "",  # chevron up: expand_less
    "": "",  # open file: open_in_new
    "": "",  # refresh
    "": "",  # info
    "": "",  # check
    "": "",  # warning
    "": "",  # error
    "": "",  # cancel: close
    "": "",  # play: play_arrow
    "": "",  # stop
    "": "",  # chart: bar_chart (drawn into the subset from Material's bar_chart path)
}
_material_family: list[str] = []


def _icon_font(code: str) -> tuple[list[str], str]:
    """The font families and character to draw `code` (a Segoe icon) with on this system."""
    if sys.platform == "win32":
        return ICON_FONTS, code
    if not _material_family:
        from src.paths import resource
        fid = QFontDatabase.addApplicationFont(str(resource(MATERIAL_FONT)))
        _material_family.extend(QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else ["Material Icons"])
    return _material_family, SEGOE_TO_MATERIAL.get(code, code)


class _Notifier(QObject):
    changed = Signal()


notifier = _Notifier()  # emits after the palette changes, so painted icons can redraw

QSS = Template("""
* { color: $text; }
QMainWindow, #Content, #Page { background: $bg; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
#Sidebar { background: $sidebar; border-right: 1px solid $border; }
#AppName { font-size: 11pt; font-weight: 600; }
#Version { color: $faint; font-size: 8.5pt; }
QPushButton#Nav { text-align: left; padding: 9px 12px; border: 1px solid transparent; border-radius: 7px;
                  background: transparent; color: $muted; font-weight: 600; }
QPushButton#Nav:hover { background: $nav_hover; color: $text; }
QPushButton#Nav:checked { background: $nav_active; color: $text; border: 1px solid $border; }

QLabel[role="h1"] { font-size: 17pt; font-weight: 600; }
QLabel[role="sub"] { color: $muted; }
QLabel[role="section"] { font-size: 11pt; font-weight: 600; }
QLabel[role="field"] { color: $muted; font-size: 8.5pt; font-weight: 600; letter-spacing: 0.4px; }
QLabel[role="hint"] { color: $muted; font-size: 9pt; }
QLabel[role="big"] { font-size: 13pt; font-weight: 600; }
QLabel[role="info"] { color: $accent; border: 1.5px solid $accent; border-radius: 8px; font-size: 7.5pt;
                      font-weight: 700; padding: 0; background: transparent; }
QLabel[role="badge"] { background: $accent; color: $on_accent; border-radius: 8px; padding: 1px 7px;
                       font-size: 7.5pt; font-weight: 700; }
QLabel[role="info"]:hover { color: $on_accent; background: $accent; }
QLabel[tone="success"] { color: $success; }
QLabel[tone="danger"] { color: $danger; }
QLabel[tone="warning"] { color: $warning; }
QLabel[tone="muted"] { color: $muted; }
QLabel[tone="accent"] { color: $accent; }
QLabel a { color: $accent; }

QFrame[card="true"] { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame[divider="true"] { background: $border; max-height: 1px; min-height: 1px; border: none; }
#FolderChip { background: $surface; border: 1px solid $border; border-radius: 8px; }

QLineEdit, QComboBox, QPlainTextEdit {
    background: $surface; border: 1px solid $border_strong; border-radius: 6px; padding: 6px 9px;
    selection-background-color: $accent; selection-color: $on_accent; }
QLineEdit:hover, QComboBox:hover { border-color: $faint; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled { color: $faint; background: $surface2; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; }
QComboBox::down-arrow { image: url("$arrow"); width: 10px; height: 10px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 6px; padding: 4px;
    selection-background-color: $accent_soft; selection-color: $text; outline: 0; }

QPushButton { background: $surface; border: 1px solid $border_strong; border-radius: 6px; padding: 6px 14px;
              font-weight: 600; }
QPushButton:hover { background: $surface2; }
QPushButton:pressed { background: $border; }
QPushButton:disabled { color: $faint; border-color: $border; background: $surface; }
QPushButton[kind="primary"] { background: $accent; color: $on_accent; border: 1px solid $accent; padding: 8px 22px; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:pressed { background: $accent_press; }
QPushButton[kind="primary"]:disabled { background: $accent_soft; border-color: $accent_soft; color: $faint; }
QPushButton[kind="link"] { background: transparent; border: none; color: $accent; padding: 2px 4px; }
QPushButton[kind="link"]:hover { color: $accent_hover; text-decoration: underline; }
QPushButton[kind="link"]:disabled { color: $faint; }
QPushButton[seg] { border-radius: 0; padding: 6px 20px; background: $surface; color: $muted; }
QPushButton[seg="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton[seg="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QPushButton[seg="mid"], QPushButton[seg="last"] { border-left: none; }
QPushButton[seg]:checked { background: $accent; color: $on_accent; border-color: $accent; }

QProgressBar { background: $border; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
QProgressBar[state="done"]::chunk { background: $success; }
QProgressBar[state="failed"]::chunk { background: $danger; }

QTableWidget { background: transparent; border: none; gridline-color: transparent; outline: 0; }
QTableWidget::item { padding: 0 10px; border-bottom: 1px solid $border; }
QTableWidget::item:selected { background: $accent_soft; color: $text; }
QHeaderView::section { background: transparent; color: $muted; border: none; border-bottom: 1px solid $border;
                       padding: 6px 10px; font-size: 8.5pt; font-weight: 600; }

QFrame[banner="info"] { background: $accent_soft; border: 1px solid $accent_soft; border-radius: 8px; }
QFrame[banner="success"] { background: $success_soft; border: 1px solid $success_soft; border-radius: 8px; }
QFrame[banner="warning"] { background: $warning_soft; border: 1px solid $warning_soft; border-radius: 8px; }
QFrame[banner="error"] { background: $danger_soft; border: 1px solid $danger_soft; border-radius: 8px; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; border-radius: 4px; min-height: 32px; margin: 0 2px; }
QScrollBar::handle:vertical:hover { background: $faint; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 5px 7px; }
QMessageBox, QDialog { background: $surface; }
QMenu { background: $surface; border: 1px solid $border; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $accent_soft; }
""")


def is_dark(mode: str) -> bool:
    if mode in ("light", "dark"):
        return mode == "dark"
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def _arrow(color: str) -> str:
    """A small chevron for combo boxes, as a file the stylesheet can point at."""
    path = Path(tempfile.gettempdir()) / f"course-summarizer-arrow-{color.lstrip('#')}.png"
    if not path.exists():
        pix = QPixmap(40, 40)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(8, 14), QPointF(20, 26), QPointF(32, 14)])
        p.end()
        pix.save(str(path))
    return path.as_posix()


def ui_font() -> QFont:
    families = set(QFontDatabase.families())
    font = QFont(next((f for f in ("Segoe UI Variable Text", "Segoe UI") if f in families), ""), 10)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def apply(app, mode: str = "system") -> None:
    global DARK_MODE
    DARK_MODE = is_dark(mode)
    T.clear()
    T.update(DARK if DARK_MODE else LIGHT)
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "surface"), (QPalette.AlternateBase, "surface2"),
                      (QPalette.Text, "text"), (QPalette.WindowText, "text"), (QPalette.ButtonText, "text"),
                      (QPalette.Button, "surface"), (QPalette.Highlight, "accent"),
                      (QPalette.HighlightedText, "on_accent"), (QPalette.ToolTipBase, "surface"),
                      (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "faint"), (QPalette.Link, "accent")):
        pal.setColor(role, QColor(T[key]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(T["faint"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(T["faint"]))
    app.setPalette(pal)
    app.setStyleSheet(QSS.substitute(T, arrow=_arrow(T["muted"])))
    notifier.changed.emit()


def glyph(code: str, color: str | None = None, size: int = 16) -> QIcon:
    """An icon drawn from the Windows icon font (Segoe Fluent Icons on Windows 11), or its Material
    twin on a Mac."""
    ratio = 2
    pix = QPixmap(size * ratio, size * ratio)
    pix.fill(Qt.transparent)
    families, code = _icon_font(code)
    font = QFont()
    font.setFamilies(families)
    font.setPixelSize(int(size * ratio * 0.8))
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setFont(font)
    p.setPen(QColor(color or T["text"]))
    p.drawText(pix.rect(), Qt.AlignCenter, code)
    p.end()
    pix.setDevicePixelRatio(ratio)
    return QIcon(pix)


def restyle(widget, **props) -> None:
    """Set style properties and make the stylesheet notice."""
    for k, v in props.items():
        widget.setProperty(k, v)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
