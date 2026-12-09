import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from src.course_scan import Chapter, CourseScan  # noqa: E402
from src.progress import Progress  # noqa: E402
from ui.chapter_list import ChapterList, picked, toggle  # noqa: E402


def test_the_lectures_box_is_read_like_main_py_reads_it():
    assert picked("", 9) is None  # all
    assert picked("1,3-4", 9) == {1, 3, 4}
    assert picked("7-", 9) == {7, 8, 9}
    assert picked("nonsense", 9) == set()


def test_clicking_lectures_writes_the_box():
    numbers = [1, 2, 3, 4, 5]
    assert toggle("", numbers, 3) == "1-2,4-5"  # drop one from all of them
    assert toggle("1-2,4-5", numbers, 3) == ""  # back to all of them
    assert toggle("2", numbers, 4) == "2,4"
    assert toggle("2", numbers, 2) == ""  # none picked means all again, as in the Mac app
    assert toggle("4-", numbers, 1) == "1,4-5"


def _scan() -> CourseScan:
    return CourseScan(Path("NLP"), lectures=[Chapter("L1 - Intro", "L1 - Intro.pdf", 1, cached=True),
                                             Chapter("L2", "L2.pdf", 2, transcript=True),
                                             Chapter("L3", "L3.pptx", 3)],
                      exercises=[Chapter("Ex1 (Exercise)", "Ex1.pdf", None, exercise=True)])


def test_the_list_follows_the_box_and_shows_each_chapters_step():
    app = QApplication.instance() or QApplication([])
    box = QLineEdit()
    chapters = ChapterList(box)
    chapters.set_scan(_scan())
    chapters.show()
    app.processEvents()
    assert [r.name for r in chapters.rows] == ["L1 - Intro", "L2", "L3"]
    assert chapters.table.item(0, 3).text() == "Summarized (free)" and not chapters.all_btn.isVisible()

    chapters._clicked(1, 2)
    assert box.text() == "1,3" and chapters.all_btn.isVisible()
    chapters._select_all()
    assert box.text() == ""

    chapters.set_exercises(True)
    assert len(chapters.rows) == 4  # exercises only run with no lecture range
    box.setText("2")
    assert len(chapters.rows) == 3

    progress = Progress(with_tests=False)
    for line in ("[1] [pipeline] Processing unit 'L2'", "[1]   Planning content boundaries..."):
        progress.feed(line)
    chapters.set_running(True)
    chapters.show_progress(progress.chapters)
    assert chapters.table.item(1, 3).text() == "Planning topics"
    chapters._clicked(0, 2)  # no picking while a run goes
    assert box.text() == "2"
    progress.feed("[1] [pipeline] Finished unit 'L2'")
    chapters.show_progress(progress.chapters)
    assert chapters.table.item(1, 3).text() == "Done"
