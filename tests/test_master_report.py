"""Exam-wide runs: exam scoping in the analysis and the master report (no browser, no DB)."""

import json

from loam_validator.analyze import analyze_combo
from loam_validator.models import ExtractedValue, FilterContext
from loam_validator.report.html import EXAM_PLAN, write_report
from loam_validator.reporting import write_ui_report

PB1 = "Preboard 1 2026-27"
PB1_ID = "12_MATHEMATICS_Preboard - 1_26-27"


def ctx(subject, grade, section, exam=True):
    return FilterContext(subject, grade, section, exam_label=PB1 if exam else None, exam_id=PB1_ID if exam else None)


def v(page, comp, item, field, text, c):
    return ExtractedValue(page, comp, item, field, text, "test", "http://x", c, {})


def class_values(subject, grade, section, card="25.50/80", student_score="20.5/80"):
    d, e = ctx(subject, grade, section, exam=False), ctx(subject, grade, section)
    return [
        # Dashboard: this exam's row, another exam's row, and an all-exams chart
        v("dashboard", "assessment_table", PB1, "Class average", "26 (32%)", d),
        v("dashboard", "assessment_table", "Mid Term 2026-27", "Class average", "33 (42%)", d),
        v("dashboard", "assessment_table", "_table", "duplicate_rows", "row repeated", d),
        v("dashboard", "chart:by_chapter", "_chart", "duplicate_labels", "label repeated", d),
        # Exam pages
        v("exam", "card:section_average", "Section average", "value", card, e),
        v("students", "student_page", "13", "Score", "20.50/80", e),
        v("exam", "analysis:by_student:table:pick_a_student_for_detailed_analysis", "13", "Score", student_score, e),
    ]


def meta(subject, grade, section, status="done"):
    return {"combo": {"subject": subject, "grade": grade, "section": section,
                      "grade_section": f"{grade}-{section}"},
            "status": status, "exams": [] if status == "no_exam" else [{"label": PB1, "id": PB1_ID}],
            "errors": []}


def test_exam_scope_drops_other_exams_and_all_exam_charts():
    values = class_values("Mathematics", "12", "A")
    scoped = analyze_combo(values, meta("Mathematics", "12", "A"), None, only_exam=PB1)
    unscoped = analyze_combo(values, meta("Mathematics", "12", "A"), None)
    anomalies = lambda r: sorted(i.field for i in r.issues if i.group == "display_anomaly")
    # The all-exams By Chapter chart's anomaly is out of scope; the exam table's own is kept.
    assert anomalies(unscoped) == ["duplicate_labels", "duplicate_rows"]
    assert anomalies(scoped) == ["duplicate_rows"]
    assert scoped.checks["display_anomaly"]["compared"] == 1
    # Exam-page checks are unaffected by the scope.
    assert scoped.checks["individual_student_marks"] == unscoped.checks["individual_student_marks"]


def test_master_report(tmp_path):
    (tmp_path / EXAM_PLAN).write_text(json.dumps({"exam": PB1}), encoding="utf-8")
    classes = tmp_path / "classes"
    # 12-A: Maths clean, Physics has a student score that disagrees between pages
    write_ui_report(classes / "Mathematics_12_A", class_values("Mathematics", "12", "A"), meta("Mathematics", "12", "A"))
    write_ui_report(classes / "Physics_12_A", class_values("Physics", "12", "A", student_score="30/80"),
                    meta("Physics", "12", "A"))
    write_ui_report(classes / "Mathematics_10_B", class_values("Mathematics", "10", "B"), meta("Mathematics", "10", "B"))
    # 9-C did not sit Preboard 1
    write_ui_report(classes / "Mathematics_9_C", [], meta("Mathematics", "9", "C", status="no_exam"))

    out = write_report(tmp_path, f"{PB1} · test", use_db=False)
    html = out.read_text(encoding="utf-8")
    assert "/*__CSS__*/" not in html and "--accent" in html  # shared stylesheet inlined
    blob = html.split('<script id="data" type="application/json">')[1].split("</script>")[0]
    data = json.loads(blob)
    assert data["exam"] == PB1
    assert sorted((c["grade_section"], c["subject"]) for c in data["classes"]) == [
        ("10-B", "Mathematics"), ("12-A", "Mathematics"), ("12-A", "Physics")]
    assert data["skipped"] == [{"subject": "Mathematics", "grade": "9", "section": "C", "grade_section": "9-C"}]
    physics = next(c for c in data["classes"] if c["subject"] == "Physics")
    assert any(i["group"] == "individual_student_marks" for i in physics["issues"])
    assert "#/section/" in html and "#/grade/" in html  # class -> section -> detail navigation
    assert out.is_absolute()


def test_grade_report_still_uses_class_layout(tmp_path):
    write_ui_report(tmp_path / "classes" / "Mathematics_12_A", class_values("Mathematics", "12", "A"),
                    meta("Mathematics", "12", "A"))
    html = write_report(tmp_path, "Grade 12 · test", use_db=False).read_text(encoding="utf-8")
    data = json.loads(html.split('<script id="data" type="application/json">')[1].split("</script>")[0])
    assert data["grades"] == ["12"] and "exam" not in data
    assert "#/class/" in html
