import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import costs_page  # noqa: E402
from ui.costs_page import by_course, money, read_log, totals  # noqa: E402


def _run(course_dir: str, date: str, cost: float, status: str = "done", course: str | None = None, **extra) -> dict:
    return {"date": date, "course": course or re.split(r"[\\/]", course_dir)[-1], "course_dir": course_dir,
            "model": "claude-haiku-5-5", "status": status, "duration_s": 75, "pdf": None, "calls": 3,
            "input_tokens": 1000, "output_tokens": 500, "cache_write_tokens": 0, "cache_read_tokens": 0,
            "cost_usd": cost, "units": {"L1 - Intro": cost}, **extra}


def _write(path, runs, junk: bool = True) -> None:
    lines = [json.dumps(r) for r in runs]
    if junk:
        lines.insert(1, '{"date": "2026-12-01T10:00:00", "cost_')  # a line cut off mid-write
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_runs_are_grouped_by_course_folder_costliest_first(tmp_path):
    nlp, ds, other_nlp = r"C:\Courses\NLP", r"C:\Courses\Data Science", r"D:\Old\NLP"
    _write(tmp_path / "usage_log.jsonl", [
        _run(nlp, "2026-12-01T10:00:00", 0.10),
        _run(ds, "2026-12-02T10:00:00", 0.50),
        _run(nlp, "2026-12-03T10:00:00", 0.20, status="failed"),
        _run(other_nlp, "2026-12-04T10:00:00", 0.05),  # same name, another folder: its own course
        _run(nlp.lower(), "2026-12-05T10:00:00", 0.30, course="NLP 2026"),  # the same folder, spelled otherwise
    ])
    runs = read_log(tmp_path / "usage_log.jsonl")
    assert len(runs) == 5 and runs[0]["date"] == "2026-12-05T10:00:00"  # the broken line is skipped

    courses = by_course(runs)
    assert [(c.name, round(c.total, 2), len(c.runs)) for c in courses] == [
        ("NLP 2026", 0.6, 3), ("Data Science", 0.5, 1), ("NLP", 0.05, 1)]
    assert [r["date"][:10] for r in courses[0].runs] == ["2026-12-05", "2026-12-03", "2026-12-01"]


def test_totals_and_the_last_pdf(tmp_path):
    runs = [_run("C:/a", "2026-12-01T10:00:00", 0.25, pdf="C:/a/a_summary.pdf"),
            _run("C:/a", "2026-12-02T10:00:00", 0.15, status="cancelled", pdf=None),
            _run("C:/b", "2026-12-03T10:00:00", 0.10, status="failed")]
    t = totals(runs)
    assert round(t["spent"], 2) == 0.5 and t["summaries"] == 1 and t["courses"] == 2 and round(t["average"], 2) == 0.5
    assert by_course(runs)[0].last_pdf == "C:/a/a_summary.pdf"
    assert totals([])["average"] is None
    assert read_log(tmp_path / "missing.jsonl") == []


def test_money_shows_small_costs_with_more_digits():
    assert money(1.234) == "$1.23" and money(0.0042) == "$0.0042" and money(0) == "$0.00"


def test_the_page_shows_the_log(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    _write(tmp_path / "usage_log.jsonl", [_run("C:/x/NLP", "2026-12-01T10:00:00", 0.25),
                                          _run("C:/x/Stats", "2026-12-02T10:00:00", 0.75)], junk=False)
    monkeypatch.setattr(costs_page, "log_path", lambda: tmp_path / "usage_log.jsonl")
    page = costs_page.CostsPage(state=None)
    page.show()
    app.processEvents()
    assert page.tiles["spent"].text() == "$1.00" and page.tiles["courses"].text() == "2"
    assert page.tiles["average"].text() == "$0.50"
    assert [name for name, _ in page.chart.items] == ["Stats", "NLP"]
    assert page.courses_lay.count() == 2 and not page.empty.isVisible()
