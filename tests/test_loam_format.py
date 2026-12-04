from loam_validator.normalize.loam_format import (
    band_index,
    exam_academic_year,
    fmt_marks,
    format_exam_date,
    format_exam_name,
)
from loam_validator.normalize.parse import parse_display, split_tooltip


def test_format_exam_name_examples_from_filters_ts():
    assert format_exam_name("11_ACCOUNTANCY_ANNUALEXAMINATION_25-26") == "Annual Exam 2025-26"
    assert format_exam_name("11_PHYSICS_UNITTEST1_25-26") == "Unit Test 1 2025-26"
    assert format_exam_name("12_Mathematics_Unit-Test -1_26_27") == "Unit Test 1 2026-27"
    assert format_exam_name("12_Accountancy_UT_1_Retest_26-27") == "Retest 2026-27"
    assert format_exam_name("Preboard 1") == "Preboard 1"  # not an id: passes through
    assert format_exam_name("11_PHYSICS_UNITTEST1_25-26", year=False) == "Unit Test 1"
    assert format_exam_name(None) == "—"


def test_exam_academic_year():
    assert exam_academic_year("11_PHYSICS_UNITTEST1_25-26") == "2025-26"
    assert exam_academic_year("Midterm") is None


def test_format_exam_date():
    assert format_exam_date("2025-07-04") == "4 Jul, 2025"
    assert format_exam_date(None) is None


def test_fmt_marks():
    assert fmt_marks(80.0) == "80"
    assert fmt_marks(34.25) == "34.25"
    assert fmt_marks(1 / 3) == "0.33"


def test_band_index():
    assert [band_index(p) for p in (0, 39.99, 40, 59.9, 60, 79.99, 80, 100, -3)] == [0, 0, 1, 1, 2, 2, 3, 3, 0]


def test_parse_display():
    assert parse_display("12 (45%)") == {"kind": "marks_pct", "marks": 12.0, "pct": 45.0}
    assert parse_display("34.25/80") == {"kind": "ratio", "got": 34.25, "max": 80.0}
    assert parse_display("—") == {"kind": "empty"}
    assert parse_display("+5%")["value"] == 5.0


def test_split_tooltip():
    t = split_tooltip(["Unit Test 1 2025-26", "12-C average score", "45%", "Sec C scored an avg of 36/80 in this exam."])
    assert t == {"label": "Unit Test 1 2025-26", "series": "12-C average score", "value": "45%",
                 "description": "Sec C scored an avg of 36/80 in this exam."}
