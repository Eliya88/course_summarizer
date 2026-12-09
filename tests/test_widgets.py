import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.widgets import ToggleRow  # noqa: E402


def _settle(app: QApplication) -> None:
    for _ in range(40):
        app.processEvents()
        time.sleep(0.01)


def test_switch_stays_in_place_and_its_knob_slides():
    app = QApplication.instance() or QApplication([])
    row = ToggleRow("Open the PDF when it's ready")
    row.resize(600, 40)
    row.show()
    app.processEvents()
    where = row.toggle.geometry()
    assert where.x() > 500  # on the right

    row.toggle.toggle()
    _settle(app)
    assert row.toggle.geometry() == where and row.toggle._pos == 1.0 and row.isChecked()

    row.toggle.toggle()
    _settle(app)
    assert row.toggle.geometry() == where and row.toggle._pos == 0.0 and not row.isChecked()


def test_mac_icons_come_from_the_bundled_material_font(monkeypatch):
    """A Mac has no Segoe icon font: every icon the UI uses must be drawn from the Material cut."""
    import sys
    from pathlib import Path

    from PySide6.QtGui import QRawFont

    from ui import theme

    QApplication.instance() or QApplication([])
    used = set()
    for f in Path(theme.__file__).parent.glob("*.py"):
        if f.name != "theme.py":
            used |= {c for c in f.read_text(encoding="utf-8") if 0xE000 <= ord(c) <= 0xF8FF}
    assert used and used <= set(theme.SEGOE_TO_MATERIAL), "a Segoe icon with no Material twin"

    raw = QRawFont(str(Path(theme.__file__).parent.parent / theme.MATERIAL_FONT), 16)
    assert all(raw.supportsCharacter(ord(c)) for c in theme.SEGOE_TO_MATERIAL.values())

    monkeypatch.setattr(sys, "platform", "darwin")
    families, code = theme._icon_font("")
    assert code == "" and "Material Icons" in families
    image = theme.glyph("", "#000000").pixmap(16, 16).toImage()
    assert any(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))
