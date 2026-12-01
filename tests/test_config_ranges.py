"""Lecture ranges (--lectures), Combine (--combine) and --rebuild by lecture number."""
from pathlib import Path

import pytest

import main
from src import config
from src.config import Unit, lecture_numbers, parse_range, range_label


@pytest.mark.parametrize("spec, last, expected", [
    ("3", 12, [3]),
    ("3-5", 12, [3, 4, 5]),
    ("L3-L5", 12, [3, 4, 5]),
    (" 3 - 5 ", 12, [3, 4, 5]),
    ("10-", 12, [10, 11, 12]),
    ("5-", 3, [5]),  # an open range past the last lecture is just its first one
    ("3,5", 12, [3, 5]),
    ("1, 3-4", 12, [1, 3, 4]),
])
def test_parse_range(spec, last, expected):
    assert parse_range(spec, last) == expected


@pytest.mark.parametrize("spec", ["", "a", "3,", "5-3", "-3"])
def test_parse_range_rejects(spec):
    with pytest.raises(ValueError):
        parse_range(spec, 12)


def test_range_label():
    assert range_label([3]) == "L3"
    assert range_label([5, 3, 4]) == "L3-5"
    assert range_label([1, 3, 4]) == "L1,3-4"


def test_lecture_numbers_from_names_else_place():
    units = [Unit(name="a", lecture_files=["L2 - Intro.pdf"]), Unit(name="b", lecture_files=["Graphs.pdf"]),
             Unit(name="c", transcript_files=["L7.txt"]), Unit(name="d", exercise_files=["Tirgul.pdf"]),
             Unit(name="e", exercise_files=["L4 ex.pdf"])]
    assert lecture_numbers(units) == [2, 2, 7, None, 4]


# -- main.main with run and build_pdf faked ---------------------------------------------------------------
@pytest.fixture
def course(tmp_path, monkeypatch):
    root = tmp_path / "NLP"
    (root / "Lectures").mkdir(parents=True)
    for n in range(1, 6):
        (root / "Lectures" / f"L{n} - Topic.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path / "data")
    calls = {}

    def fake_run(course, **kw):
        calls["run"] = kw
        calls["units"] = [course.units[p - 1].name for p in kw["select"]]
        return ["cover"] + ["section"] * len(kw["select"])

    def fake_build(sections, output_path, course_name=None, chapter_titles=None):
        calls["pdf"], calls["title"] = output_path, course_name
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"%PDF-1.4")
        return output_path

    monkeypatch.setattr(main, "run", fake_run)
    monkeypatch.setattr(main, "build_pdf", fake_build)
    calls["root"] = root
    return calls


def test_lectures_open_range(course):
    main.main(["--course-dir", str(course["root"]), "--lectures", "2-"])
    assert course["units"] == [f"L{n} - Topic" for n in range(2, 6)]
    assert course["pdf"].name == "NLP_summary_L2-5.pdf"
    assert course["title"] == "NLP L2-5"
    assert (course["root"] / "NLP_summary_L2-5.pdf").exists()


def test_lectures_with_no_match_is_an_error(course):
    with pytest.raises(SystemExit):
        main.main(["--course-dir", str(course["root"]), "--lectures", "9"])


def test_combine_uses_only_cached_lectures(course, monkeypatch, capsys):
    monkeypatch.setattr(main, "is_cached", lambda c, u: u.name[1] in "124")
    main.main(["--course-dir", str(course["root"]), "--combine"])
    assert course["units"] == ["L1 - Topic", "L2 - Topic", "L4 - Topic"]
    assert course["run"]["cached_only"] is True
    assert course["pdf"].name == "NLP_summary.pdf"
    assert "Skipped (not summarized yet): L3 - Topic, L5 - Topic" in capsys.readouterr().out


def test_combine_with_nothing_cached_stops(course, monkeypatch):
    monkeypatch.setattr(main, "is_cached", lambda c, u: False)
    with pytest.raises(SystemExit):
        main.main(["--course-dir", str(course["root"]), "--combine"])


def test_combine_rejects_lectures(course):
    with pytest.raises(SystemExit):
        main.main(["--course-dir", str(course["root"]), "--combine", "--lectures", "2"])


def test_rebuild_goes_by_lecture_number_within_a_range(course):
    main.main(["--course-dir", str(course["root"]), "--lectures", "3-5", "--rebuild", "4"])
    assert course["run"]["select"] == [3, 4, 5]
    assert course["run"]["rebuild"] == frozenset({4})


def test_rebuild_unknown_lecture_is_an_error(course):
    with pytest.raises(SystemExit):
        main.main(["--course-dir", str(course["root"]), "--rebuild", "8"])
