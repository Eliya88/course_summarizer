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
