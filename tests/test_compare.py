"""Expected-value computation + comparison against an in-memory fake DB.

This exercises the logic only; it is NOT a database validation."""

from loam_validator.compare.comparator import compare, summarize, summarize_by_check
from loam_validator.compare.expected import compute_expected
from loam_validator.db.adapter import (
    ChapterStat,
    ExamInfo,
    PaperQuestion,
    QuestionStat,
    RosterRow,
    StudentChapterStat,
)
from loam_validator.models import ExtractedValue, FilterContext

UT1 = "12_Mathematics_Unit-Test -1_25_26"
UT2 = "12_Mathematics_Unit-Test -2_25_26"


class FakeDb:
    def __init__(self):
        self.rosters = {
            ("C", UT1): [RosterRow("1", "A1", 30.0, 40.0, "ASHA"), RosterRow("2", "A2", 15.5, 40.0, "BEN"),
                         RosterRow("3", "A3", None, None, "CAL")],
            ("C", UT2): [RosterRow("1", "A1", 36.0, 40.0, "ASHA"), RosterRow("2", "A2", 20.0, 40.0, "BEN")],
            ("D", UT1): [RosterRow("9", "B9", 10.0, 40.0)],
            ("D", UT2): [RosterRow("9", "B9", 12.0, 40.0)],
        }
        self.infos = {UT1: ExamInfo(UT1, "2025-07-04", 40.0), UT2: ExamInfo(UT2, "2025-08-10", 40.0)}

    def roster(self, grade, section, subject, exam):
        return self.rosters.get((section, exam), [])

    def exam_info(self, grade, subject, exam):
        return self.infos.get(exam)

    def combos(self, grade, subject):
        return [{"grade": "12", "subject": "Mathematics", "section": s, "exam": e} for s in "CD" for e in (UT1, UT2)]

    def question_stats(self, grade, section, subject, exam):
        return [QuestionStat(1.0, 2, 0.93, 2.0, 46.5),   # 46.5 -> Math.round -> 47
                QuestionStat(17.0, 2, 3.0, 5.0, 60.0)]

    def paper_questions(self, grade, subject, exam):
        return [
            PaperQuestion(11, 1.0, 2.0, None, "Relations and Functions", "Types of Functions"),
            PaperQuestion(12, 17.1, 5.0, "g17", None, ""),            # OR alternative
            PaperQuestion(13, 17.2, 5.0, "g17", "Matrices", "Transpose"),
            PaperQuestion(14, 18.0, 3.0, None, None, None),           # no crop stat, no mapping
        ]

    def chapter_stats(self, grade, section, subject, exams):
        if exams == [UT1]:
            return [ChapterStat("Determinants", 60.6, 9.0, 5.5, 21), ChapterStat("Matrices", None, 6.0, None, 0)]
        return [ChapterStat("Determinants", 35.0, 10.0, 3.5, 40)]

    def student_chapter_stats(self, grade, section, subject, exams):
        return [StudentChapterStat("s1", "A1", "1", "Determinants", 6.0, 9.0),
                StudentChapterStat("s1", "A1", "1", "Matrices", 3.5, 6.0),
                StudentChapterStat("s2", "A2", "2", "Determinants", 4.5, 9.0),
                StudentChapterStat("s2", "A2", "2", "Matrices", 3.0, 6.0)]  # tie at 50%: name order


def ui(page, component, item, field, text, exam_id=None, extra=None):
    label = "Unit Test 1 2025-26" if exam_id == UT1 else "Unit Test 2 2025-26" if exam_id else None
    ctx = FilterContext("Mathematics", "12", "C", exam_label=label, exam_id=exam_id)
    return ExtractedValue(page, component, item, field, text, "test", "http://x", ctx, extra or {})


def run(values):
    return {r.key: r for r in compare(values, compute_expected(values, FakeDb()))}


def test_dashboard_and_exam_card():
    values = [
        ui("dashboard", "assessment_table", "Unit Test 1 2025-26", "Class average", "23 (57%)", extra={"exam_id": UT1}),
        ui("dashboard", "assessment_table", "Unit Test 1 2025-26", "Max marks", "40", extra={"exam_id": UT1}),
        ui("dashboard", "assessment_table", "Unit Test 1 2025-26", "Date", "4 Jul, 2025", extra={"exam_id": UT1}),
        ui("dashboard", "assessment_table", "Unit Test 2 2025-26", "Class average", "28 (70%)", extra={"exam_id": UT2}),
        ui("dashboard", "chart:by_exam", "Unit Test 2 2025-26", "tooltip_value", "70%"),
        ui("dashboard", "chart:by_student", "60–80%", "tooltip_value", "1"),
        ui("dashboard", "chart:by_chapter", "Determinants", "tooltip_value", "35%"),
        ui("dashboard", "chart:by_chapter", "Determinants", "tooltip_text",
           "This chapter was worth 10 marks across all exams. Sec C scored 3.50/10 across all exams."),
        ui("dashboard", "chart:by_chapter", "Integrals", "tooltip_value", "20%"),
        ui("exam", "card:section_average", "Section average", "value", "28/40", exam_id=UT2),
        ui("exam", "card:section_average", "Section average", "trend_value", "+12%", exam_id=UT2),
        ui("exam", "card:section_average", "Section average", "trend_label", "from Unit Test 1 2025-26", exam_id=UT2),
    ]
    r = run(values)
    # UT1 marked: 30, 15.5 -> mean 22.75 -> Math.round 23; 100*22.75/40 = 56.875 -> 57
    assert r["dashboard|assessment_table|Unit Test 1 2025-26|Class average"].status == "PASS"
    assert r["dashboard|assessment_table|Unit Test 1 2025-26|Date"].status == "PASS"
    assert r["dashboard|chart:by_exam|Unit Test 2 2025-26|tooltip_value"].status == "PASS"
    # A1: 66/80 = 82.5% (80%+), A2: 35.5/80 = 44.4% (40-60%) -> 60-80% band is 0, so "1" fails
    assert r["dashboard|chart:by_student|60–80%|tooltip_value"].status == "FAIL"
    assert r["dashboard|chart:by_chapter|Determinants|tooltip_value"].status == "PASS"
    assert r["dashboard|chart:by_chapter|Determinants|tooltip_text"].status == "PASS"
    assert r["dashboard|chart:by_chapter|Integrals|tooltip_value"].status == "NO_DB_RULE"
    # UT2 avg 28/40. The card's trend row is out of scope: extracted, never compared.
    assert r["exam|card:section_average|Section average|value"].status == "PASS"
    assert r["exam|card:section_average|Section average|trend_value"].status == "NO_DB_RULE"
    assert r["exam|card:section_average|Section average|trend_label"].status == "NO_DB_RULE"


def test_questions_page():
    values = [
        ui("questions", "question_page", "Q1", "Class avg", "47%", exam_id=UT1),
        ui("questions", "question_page", "Q1", "Marks", "2", exam_id=UT1),
        ui("questions", "question_page", "Q1", "Chapter", "Relations and Functions", exam_id=UT1),
        ui("questions", "question_page", "Q1", "Concept", "Types of Functions", exam_id=UT1),
        ui("questions", "question_page", "Q17", "Marks", "10", exam_id=UT1),     # OR question: should be 5
        ui("questions", "question_page", "Q17", "Chapter", "Matrices", exam_id=UT1),  # first NON-null part
        ui("questions", "question_page", "Q17", "Concept", "Transpose", exam_id=UT1),  # '' is skipped too
        ui("questions", "question_page", "Q18", "Class avg", "0%", exam_id=UT1),
        ui("questions", "question_page", "Q18", "Chapter", "—", exam_id=UT1),
    ]
    r = run(values)
    assert r["questions|question_page|Q1|Class avg"].status == "PASS"  # 46.5 rounds half up to 47
    assert r["questions|question_page|Q1|Marks"].check == "question_max_marks"
    assert all(r[f"questions|question_page|Q1|{f}"].status == "PASS" for f in ("Marks", "Chapter", "Concept"))
    assert r["questions|question_page|Q17|Marks"].expected_text == "5"
    assert r["questions|question_page|Q17|Marks"].status == "FAIL"
    assert r["questions|question_page|Q17|Chapter"].status == "PASS"
    assert r["questions|question_page|Q17|Concept"].status == "PASS"
    assert r["questions|question_page|Q18|Class avg"].status == "NO_DB_RULE"  # analytics fallback
    assert r["questions|question_page|Q18|Chapter"].status == "PASS"
    assert r["questions|question_page|Q18|Marks"].status == "MISSING_IN_UI"


def test_chapters_page():
    values = [
        ui("chapters", "chapter_page", "Determinants", "Class average", "5.50 (60.6%)", exam_id=UT1),
        ui("chapters", "chapter_page", "Determinants", "Max marks", "9", exam_id=UT1),
    ]
    r = run(values)
    assert r["chapters|chapter_page|Determinants|Class average"].status == "PASS"
    assert r["chapters|chapter_page|Determinants|Max marks"].check == "chapter_max_marks"
    assert "chapters|chapter_page|Matrices|Class average" not in r  # avgPct null: page drops the row


def test_students_and_details():
    values = [
        ui("students", "student_page", "1", "Score", "30/40", exam_id=UT1),
        ui("students", "student_page", "2", "Score", "15.50/40", exam_id=UT1),
        ui("students", "student_page", "3", "Score", "—", exam_id=UT1),
        ui("students", "student_page", "1", "Student name", "ASHA", exam_id=UT1),
        ui("students", "student_page", "1", "Strongest", "Determinants", exam_id=UT1),  # 66.7% vs 58.3%
        ui("students", "student_page", "1", "Weakest", "Matrices", exam_id=UT1),
        ui("students", "student_page", "2", "Strongest", "Determinants", exam_id=UT1),  # 50/50 tie
        ui("students", "student_page", "2", "Weakest", "Matrices", exam_id=UT1),
        ui("student_detail", "chart:by_chapter", "1|Matrices", "tooltip_value", "3.50/6", exam_id=UT1,
           extra={"roll": "1", "admission": "A1"}),
        ui("student_detail", "chart:by_chapter", "1|Matrices", "tooltip_text",
           "This chapter was worth 6 marks in the exam.", exam_id=UT1, extra={"roll": "1", "admission": "A1"}),
    ]
    r = run(values)
    for k in ("1|Score", "2|Score", "3|Score", "1|Student name", "1|Strongest", "1|Weakest",
              "2|Strongest", "2|Weakest"):
        assert r[f"students|student_page|{k}"].status == "PASS", k
    assert r["student_detail|chart:by_chapter|1|Matrices|tooltip_value"].status == "PASS"
    assert r["student_detail|chart:by_chapter|1|Matrices|tooltip_text"].status == "PASS"
    # Determinants for student 1 was expected but not extracted
    assert r["student_detail|chart:by_chapter|1|Determinants|tooltip_value"].status == "MISSING_IN_UI"
    by_check = summarize_by_check(list(r.values()))
    assert by_check["individual_student_marks"]["PASS"] == 4
    assert by_check["student_chapter_stats"]["PASS"] == 5
    assert "FAIL" not in summarize(list(r.values()))
