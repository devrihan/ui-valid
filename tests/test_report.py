"""Cross-page checks, per-class analysis and the HTML report (no browser, no DB)."""

import json

from loam_validator.analyze import analyze_combo
from loam_validator.compare.consistency import cross_page_checks
from loam_validator.models import ExtractedValue, FilterContext
from loam_validator.report.html import write_report
from loam_validator.reporting import write_ui_report

EXAM = "12_Mathematics_Unit-Test -1_26_27"
CTX = FilterContext("Mathematics", "12", "C", exam_label="Unit Test 1 2026-27", exam_id=EXAM)
DASH_CTX = FilterContext("Mathematics", "12", "C")


def v(page, comp, item, field, text, extra=None, ctx=CTX):
    return ExtractedValue(page, comp, item, field, text, "test", "http://x", ctx, extra or {})


QT = "analysis:by_question:table:pick_a_question_for_detailed_analysis"
CT = "analysis:by_chapter:table:pick_a_chapter_for_detailed_analysis"
ST = "analysis:by_student:table:pick_a_student_for_detailed_analysis"

VALUES = [
    v("dashboard", "assessment_table", "Unit Test 1 2026-27", "Class average", "21 (54%)", {"exam_id": EXAM},
      ctx=DASH_CTX),
    v("exam", "card:section_average", "Section average", "value", "21.48/40"),
    # /question vs Analysis: Q1 has two different rows there, Q2 agrees, Q3 differs beyond rounding
    v("questions", "question_page", "Q1", "Class avg", "46%"),
    v("exam", QT, "Q1", "Class avg", "100%"), v("exam", QT, "Q1 (#2)", "Class avg", "43%"),
    v("questions", "question_page", "Q2", "Class avg", "64%"), v("exam", QT, "Q2", "Class avg", "65%"),
    v("questions", "question_page", "Q3", "Class avg", "73%"), v("exam", QT, "Q3", "Class avg", "75%"),
    v("questions", "question_page", "Q2", "Chapter", "Matrices"), v("exam", QT, "Q2", "Chapter", "MATRICES"),
    # /chapter 60.6% vs Analysis 61% (rounding) and Max marks vs tooltip
    v("chapters", "chapter_page", "Determinants", "Class average", "5.50 (60.6%)"),
    v("exam", CT, "DETERMINANTS", "Class avg", "61%"),
    v("chapters", "chapter_page", "Determinants", "Max marks", "9"),
    v("exam", "analysis:chart:by_chapter", "Determinants", "tooltip_text",
      "This chapter was worth 9 marks on this exam. Sec C scored 5.50/9 on avg."),
    # /student vs Analysis vs student detail
    v("students", "student_page", "12", "Score", "20.50/40"), v("exam", ST, "12", "Score", "20.5/40"),
    v("students", "student_page", "12", "Strongest", "Determinants"), v("exam", ST, "12", "Strongest", "Matrices"),
    v("student_detail", "chart:by_chapter", "12|Determinants", "tooltip_value", "6/9"),
    v("student_detail", "chart:by_chapter", "12|Matrices", "tooltip_value", "4/6"),  # tie at 66.7%
    # anomaly bookkeeping
    v("exam", QT, "_table", "stale_rows", "12 rows from earlier pages stayed on screen after paging"),
]


def by_key(results):
    return {(r.check, r.where.split(" · ")[-2], r.where.split(" · ")[-1], r.key.endswith("|chart")): r
            for r in results}


def test_cross_page_checks():
    res = cross_page_checks([x for x in VALUES if x.page != "dashboard"],
                            [x for x in VALUES if x.page == "dashboard"])
    r = by_key(res)
    assert r[("question_stats", "Q1", "Class avg", False)].status == "FAIL"   # two rows on the other page
    assert r[("question_stats", "Q2", "Class avg", False)].status == "PASS"   # 1 point = display rounding
    assert r[("question_stats", "Q3", "Class avg", False)].status == "FAIL"   # 2 points
    assert r[("question_mapping", "Q2", "Chapter", False)].status == "PASS"   # case-insensitive
    assert r[("chapter_average", "Determinants", "Class average", False)].status == "PASS"
    assert r[("chapter_max_marks", "Determinants", "Max marks", False)].status == "PASS"
    assert r[("individual_student_marks", "12", "Score", False)].status == "PASS"
    statuses = {x.status for x in res if x.check == "student_chapter_stats"}
    assert statuses == {"PASS", "FAIL"}  # detail chart tie accepts Determinants; Analysis says Matrices
    assert r[("section_average", "Section average", "value", False)].status == "PASS"


def test_analyze_and_html(tmp_path):
    cls = tmp_path / "classes" / "Mathematics_12_C"
    write_ui_report(cls, VALUES, {"combo": {"subject": "Mathematics", "grade": "12", "section": "C"},
                                  "status": "partial", "exams": [{"label": "Unit Test 1 2026-27", "id": EXAM}],
                                  "errors": [{"step": "/student", "exam": "Unit Test 1 2026-27",
                                              "error": "NavigationError: boom", "url": "http://x"}]})
    report = analyze_combo(VALUES, {"combo": {"subject": "Mathematics", "grade": "12", "section": "C"},
                                    "errors": [{"step": "/student", "exam": "x", "error": "boom"}]}, None)
    groups = {i.group for i in report.issues}
    assert {"question_stats", "display_anomaly", "run_error", "student_chapter_stats"} <= groups
    assert report.checks["question_stats"] == {"compared": 3, "failed": 2}

    out = write_report(tmp_path, "Grade 12 · test", use_db=False)
    html = out.read_text(encoding="utf-8")
    blob = html.split('<script id="data" type="application/json">')[1].split("</script>")[0]
    data = json.loads(blob)
    assert data["db_compared"] is False
    assert data["classes"][0]["grade_section"] == "12-C"
    assert data["classes"][0]["status"] == "partial"
    assert "</script" not in blob  # values can't break out of the data block
