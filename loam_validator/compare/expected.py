"""Compute what the frontend SHOULD display, from PostgreSQL rows.

Each function mirrors one LOAM code path step for step — same filters, same
order of floating-point operations, same JS rounding — so a mismatch means
the data or the frontend disagrees, not the validator's arithmetic.
Aggregates the backend computes in SQL (question/chapter stats) are computed
by the same SQL in PostgreSQL (db/queries.py); only the frontend's own
formatting is applied here.

Scope is taken from the UI itself: exam ids come from the links the dashboard
rendered, students from the rows the /student page listed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from loam_validator.db.adapter import ExamInfo, MarksSource, RosterRow
from loam_validator.models import ExpectedValue, ExtractedValue, FilterContext, make_key
from loam_validator.normalize.jsfmt import js_mean, js_number_to_string as js_str, js_round, js_sum
from loam_validator.normalize.loam_format import (
    PERFORMANCE_BANDS,
    band_index,
    fmt_marks,
    format_exam_date,
    format_exam_name,
)

DASH = "—"
Adder = Callable[..., None]


def _adder(out: list[ExpectedValue], page: str) -> Adder:
    def add(component: str, item: str, field: str, text: str, rule: str, check: str, **inputs) -> None:
        out.append(ExpectedValue(make_key(page, component, item, field), text, rule, inputs, check))
    return add


def _marked(rows: list[RosterRow]) -> list[RosterRow]:
    # "Only students whose papers are actually marked" (dashboard.ts)
    return [r for r in rows if r.total_marks is not None and (r.total_max or 0) > 0]


def _norm_roll(roll: str) -> str:
    """app/lib/students.ts normRoll: '016' and '16' are the same student."""
    return roll.lstrip("0") or roll


def _context(ui: list[ExtractedValue], page: str) -> FilterContext | None:
    for v in ui:
        if v.page == page:
            return v.context
    return None


def _ui_exams(ui: list[ExtractedValue]) -> dict[str, str]:
    """Exam display name -> backend exam id, read from the dashboard table links."""
    out: dict[str, str] = {}
    for v in ui:
        if v.page == "dashboard" and v.component == "assessment_table" and v.extra.get("exam_id"):
            out.setdefault(v.item, v.extra["exam_id"])
    return out


# ── dashboard (app/lib/dashboard.ts) ────────────────────────────────────────


@dataclass
class ExamStats:
    exam: str
    rows: list[RosterRow]
    marked: list[RosterRow]
    avg: float
    max: float | None
    pct: float
    info: ExamInfo | None
    grade_avg: float | None


def _exam_stats(src: MarksSource, ctx: FilterContext, exam: str, combos: list[dict]) -> ExamStats:
    """fetchDashboardData -> one perExam entry."""
    r = src.roster(ctx.grade, ctx.section, ctx.subject, exam)
    info = src.exam_info(ctx.grade, ctx.subject, exam)
    marked = _marked(r)
    avg = js_mean([x.total_marks for x in marked])  # type: ignore[misc]
    crops_max = max(x.total_max for x in marked) if marked else None  # type: ignore[type-var]
    mx = crops_max if crops_max is not None else (info.max_marks if info else None)
    pct = js_round((100 * avg) / mx) if mx else js_round(avg)

    # Weighted grade average over the sections the cohort combos list for this exam.
    sections = list(dict.fromkeys(c["section"] for c in combos if c["exam"] == exam))
    by_section = []
    for section in sections:
        rows = r if section == ctx.section else src.roster(ctx.grade, section, ctx.subject, exam)
        m = _marked(rows)
        by_section.append((js_mean([x.total_marks for x in m]), len(m)))  # type: ignore[misc]
    total = sum(c for _, c in by_section)
    grade_avg = None
    if total > 0:
        acc = 0.0
        for a, c in by_section:
            acc += a * c
        grade_avg = acc / total
    return ExamStats(exam, r, marked, avg, mx, pct, info, grade_avg)


def expected_dashboard(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    ctx = _context(ui, "dashboard")
    if ctx is None:
        return []
    exams = _ui_exams(ui)
    if not exams:
        return []
    combos = src.combos(ctx.grade, ctx.subject)
    stats = [_exam_stats(src, ctx, exam_id, combos) for exam_id in exams.values()]
    out: list[ExpectedValue] = []
    add = _adder(out, "dashboard")

    # Assessment table + grid cards (`assessments`)
    for e in stats:
        name = format_exam_name(e.exam)
        has = len(e.marked) > 0
        avg_r = js_round(e.avg) if has else None
        inputs = dict(exam_id=e.exam, marked=len(e.marked), roster=len(e.rows), avg=e.avg, max=e.max)
        add("assessment_table", name, "Class average",
            f"{js_str(avg_r)} ({js_str(e.pct)}%)" if has else DASH,
            "`${avg} (${avgPct}%)`, avg=Math.round(mean(totalMarks)), avgPct=Math.round(100*avg/max)",
            "section_average", **inputs)
        add("assessment_table", name, "Max marks", js_str(e.max) if e.max is not None else DASH,
            "String(max(totalMaxMarks of marked) ?? exam_info.maxMarks)", "exam_overview", **inputs)
        date = format_exam_date(e.info.exam_date if e.info else None) or DASH
        add("assessment_table", name, "Date", date, "formatExamDate(question_papers.exam_date)", "exam_overview",
            **inputs)
        marks = js_str(e.max) if e.max is not None else DASH
        add("assessment_cards", name, "subtitle", f"{date} · {marks} marks", "StatCard subtitle", "exam_overview",
            **inputs)
        add("assessment_cards", name, "Class average", js_str(avg_r) if has else DASH, "StatCard avg, suffix ''",
            "section_average", **inputs)

    # By Exam trend: marked, non-retest exams (`trend`)
    for e in stats:
        if not e.marked or "retest" in e.exam.lower():
            continue
        name = format_exam_name(e.exam)
        inputs = dict(exam_id=e.exam, avg=e.avg, max=e.max)
        add("chart:by_exam", name, "tooltip_value", f"{js_str(e.pct)}%", "trend score = Math.round(100*avg/max)",
            "section_average", **inputs)
        # tooltip_text is deliberately not checked: its "above/around/below the
        # grade's performance" sentence is out of scope. The average it quotes is
        # covered by tooltip_value and the assessment table/cards.

    # By Chapter: chapter-stats over the year's exams (`chapters`)
    for c in src.chapter_stats(ctx.grade, ctx.section, ctx.subject, list(exams.values())):
        if c.avg_pct is None:
            continue
        if c.avg_marks is not None and c.chapter_max is not None:
            text = (f"This chapter was worth {fmt_marks(c.chapter_max)} marks across all exams. "
                    f"Sec {ctx.section} scored {fmt_marks(c.avg_marks)}/{fmt_marks(c.chapter_max)} across all exams.")
        else:
            text = f"Sec {ctx.section} averaged {js_str(c.avg_pct)}% across all exams in this chapter."
        inputs = dict(avg_pct=c.avg_pct, avg_marks=c.avg_marks, chapter_max=c.chapter_max, exams=list(exams.values()))
        add("chart:by_chapter", c.chapter, "tooltip_value", f"{js_str(js_round(c.avg_pct))}%",
            "Math.round(chapter-stats avgPct)", "chapter_average", **inputs)
        add("chart:by_chapter", c.chapter, "tooltip_text", text,
            "chapter worth fmt(chapterMax); scored fmt(avgMarks)/fmt(chapterMax)", "chapter_average", **inputs)

    # By Student distribution: per-student % over ALL listed exams (pctBands)
    per_student: dict[str, list[float]] = {}
    for e in stats:
        for r in e.marked:
            key = r.admission_no if r.admission_no is not None else r.roll_number
            acc = per_student.setdefault(key, [0.0, 0.0])
            acc[0] += r.total_marks or 0
            acc[1] += r.total_max or 0
    counts = [0] * len(PERFORMANCE_BANDS)
    for got, mx in per_student.values():
        if mx > 0:
            counts[band_index(max(0.0, (100 * got) / mx))] += 1
    for band, c in zip(PERFORMANCE_BANDS, counts):
        text = f"{c} student{'' if c == 1 else 's'} in Section {ctx.section} {band['phrase']} across all exams."
        add("chart:by_student", band["label"], "tooltip_value", str(c), "count of students per band",
            "exam_overview", students=len(per_student))
        add("chart:by_student", band["label"], "tooltip_text", text, "pctBands tooltip", "exam_overview",
            students=len(per_student))
    return out


# ── exam page Section average card ──────────────────────────────────────────


def expected_exam_page(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    """app/(dashboard)/exam/[examId]/page.tsx — Section average card."""
    ctx = _context(ui, "exam")
    if ctx is None or not ctx.exam_id:
        return []
    exam = ctx.exam_id

    def section_avg_pct(exam_id: str) -> tuple[float, float] | None:
        m = _marked(src.roster(ctx.grade, ctx.section, ctx.subject, exam_id))
        if not m:
            return None
        a = js_sum(x.total_marks for x in m) / len(m)  # type: ignore[misc]
        mx = max(x.total_max for x in m)  # type: ignore[type-var]
        return a, (100 * a) / mx

    cur = section_avg_pct(exam)
    info = src.exam_info(ctx.grade, ctx.subject, exam)
    avg = cur[0] if cur else None
    pct_raw = cur[1] if cur else None

    max_marks = info.max_marks if info else None
    value = f"{fmt_marks(avg)}/{fmt_marks(max_marks)}" if avg is not None and max_marks else DASH

    # The card's trend row ("-10% from Mid Term") is deliberately not checked;
    # only the section average itself is in scope.
    out: list[ExpectedValue] = []
    add = _adder(out, "exam")
    inputs = dict(exam_id=exam, avg=avg, pct_raw=pct_raw, max_marks=max_marks)
    item = "Section average"
    add("card:section_average", item, "value", value,
        "avg.toFixed(2)/question_papers.max_marks (fmt: integer ? String : toFixed(2))", "section_average", **inputs)
    return out


# ── /question (app/lib/questions.ts fetchQuestions) ─────────────────────────


def expected_questions_page(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    ctx = _context(ui, "questions")
    if ctx is None or not ctx.exam_id:
        return []
    paper = src.paper_questions(ctx.grade, ctx.subject, ctx.exam_id)
    crop = {s.question_number: s for s in src.question_stats(ctx.grade, ctx.section, ctx.subject, ctx.exam_id)}

    by_whole: dict[int, list] = {}
    for p in paper:
        by_whole.setdefault(math.trunc(p.question_number), []).append(p)

    out: list[ExpectedValue] = []
    add = _adder(out, "questions")
    for num, parts in by_whole.items():
        parts = sorted(parts, key=lambda p: p.question_number)  # stable, like Array.sort

        def pick(get):
            for part in parts:
                v = get(part)
                if v is not None and v != "":
                    return v
            return None

        c = crop.get(float(num))
        is_or = any(p.option_group not in (None, "") for p in parts)
        sum_of_part_marks = js_sum((p.max_marks or 0) for p in parts)
        marks = c.max_marks if is_or and c is not None and c.max_marks is not None else sum_of_part_marks
        item = f"Q{num}"
        inputs = dict(exam_id=ctx.exam_id, question_ids=[p.id for p in parts], is_or=is_or,
                      crop_accuracy=c.accuracy if c else None, crop_max=c.max_marks if c else None,
                      crop_students=c.students if c else None)

        add("question_page", item, "Chapter", pick(lambda p: p.chapter_name) or DASH,
            "first sub-part's COALESCE(questions.chapter_id -> chapters.name, concept -> chapter)",
            "question_mapping", **inputs)
        add("question_page", item, "Concept", pick(lambda p: p.concept) or DASH,
            "first sub-part's concepts.name", "question_mapping", **inputs)
        add("question_page", item, "Marks", js_str(marks),
            "OR-question ? question-stats maxMarks : sum of sub-part questions.max_marks", "question_max_marks",
            **inputs)
        if c is not None and c.accuracy is not None:
            add("question_page", item, "Class avg", f"{js_str(js_round(c.accuracy))}%",
                "Math.round(question-stats accuracy) — accuracy = ROUND(100*AVG(marks/whole-question max), 1)",
                "question_stats", **inputs)
        # No crop stat: the page falls back to LLM-analytics accuracy, which is
        # not a marks table — no rule, the value shows as NO_DB_RULE.
    return out


# ── /chapter (app/lib/chapters.ts fetchChapters) ────────────────────────────


def expected_chapters_page(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    ctx = _context(ui, "chapters")
    if ctx is None or not ctx.exam_id:
        return []
    out: list[ExpectedValue] = []
    add = _adder(out, "chapters")
    for c in src.chapter_stats(ctx.grade, ctx.section, ctx.subject, [ctx.exam_id]):
        if c.avg_pct is None:
            continue
        display = (f"{js_str(c.avg_pct)}%" if c.avg_marks is None
                   else f"{fmt_marks(c.avg_marks)} ({js_str(c.avg_pct)}%)")
        inputs = dict(exam_id=ctx.exam_id, avg_pct=c.avg_pct, avg_marks=c.avg_marks, chapter_max=c.chapter_max,
                      student_exams=c.student_exams)
        add("chapter_page", c.chapter, "Class average", display,
            "`${fmtMarks(avgMarks)} (${avgPct}%)` from chapter-stats", "chapter_average", **inputs)
        add("chapter_page", c.chapter, "Max marks", js_str(c.chapter_max) if c.chapter_max is not None else DASH,
            "chapter-stats chapterMax (whole-question attemptable max, OR-groups once)", "chapter_max_marks",
            **inputs)
    return out


# ── /student (app/lib/students.ts fetchStudents) + student detail ───────────


def _chapters_by_student(src: MarksSource, ctx: FilterContext) -> dict[str, list]:
    rows = src.student_chapter_stats(ctx.grade, ctx.section, ctx.subject, [ctx.exam_id])  # type: ignore[list-item]
    by: dict[str, list] = {}
    for cs in rows:
        key = cs.admission_no if cs.admission_no is not None else _norm_roll(cs.roll_number or "")
        if key:
            by.setdefault(key, []).append(cs)
    return by


def expected_students_page(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    ctx = _context(ui, "students")
    if ctx is None or not ctx.exam_id:
        return []
    roster = src.roster(ctx.grade, ctx.section, ctx.subject, ctx.exam_id)
    chapters = _chapters_by_student(src, ctx)

    students: dict[str, dict] = {}
    for r in roster:
        key = r.admission_no if r.admission_no is not None else _norm_roll(r.roll_number)
        s = students.setdefault(key, {"roll": r.roll_number, "name": r.student_name, "got": 0.0, "max": 0.0,
                                      "marked": False})
        if r.total_marks is not None and (r.total_max or 0) > 0:
            s["marked"] = True
            s["got"] += r.total_marks
            s["max"] += r.total_max

    out: list[ExpectedValue] = []
    add = _adder(out, "students")
    for key, s in students.items():
        roll = s["roll"]
        score = f"{fmt_marks(s['got'])}/{fmt_marks(s['max'])}" if s["marked"] else DASH
        inputs = dict(exam_id=ctx.exam_id, admission_no=key, got=s["got"], max=s["max"])
        if s["name"] is not None:
            add("student_page", roll, "Student name", s["name"], "roster student_name", "individual_student_marks",
                **inputs)
        add("student_page", roll, "Score", score, "fmt(student_total_marks)/fmt(student_total_max), marked papers only",
            "individual_student_marks", **inputs)
        mine = [c for c in chapters.get(key, []) if c.chapter_max]
        if mine:
            ranked = sorted(mine, key=lambda c: (100 * c.got) / c.chapter_max, reverse=True)  # stable
            pcts = {c.chapter: round((100 * c.got) / c.chapter_max, 2) for c in mine}
            add("student_page", roll, "Strongest", ranked[0].chapter,
                "highest 100*got/chapterMax from student-chapter-stats (ties: chapter-name order)",
                "student_chapter_stats", chapter_pcts=pcts, **inputs)
            add("student_page", roll, "Weakest", ranked[-1].chapter,
                "lowest 100*got/chapterMax from student-chapter-stats (ties: chapter-name order)",
                "student_chapter_stats", chapter_pcts=pcts, **inputs)
        # No chapter rows: the page falls back to LLM analytics — no rule.
    return out


def expected_student_details(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    """Student detail (app/(dashboard)/student/[studentId]/page.tsx) By Chapter chart."""
    ctx = _context(ui, "student_detail")
    if ctx is None or not ctx.exam_id:
        return []
    opened: dict[str, str] = {}
    for v in ui:
        if v.page == "student_detail" and v.extra.get("roll") is not None:
            opened.setdefault(v.extra["roll"], v.extra.get("admission", ""))
    rows = src.student_chapter_stats(ctx.grade, ctx.section, ctx.subject, [ctx.exam_id])

    out: list[ExpectedValue] = []
    add = _adder(out, "student_detail")
    for roll, admission in opened.items():
        if not admission:
            continue  # the page only fetches chapter stats with an admission number
        for c in rows:
            if c.admission_no != admission or not c.chapter_max > 0:
                continue
            item = f"{roll}|{c.chapter}"
            inputs = dict(exam_id=ctx.exam_id, admission_no=admission, got=c.got, chapter_max=c.chapter_max)
            add("chart:by_chapter", item, "tooltip_value", f"{fmt_marks(c.got)}/{fmt_marks(c.chapter_max)}",
                "fmtNum(got)/fmtNum(chapterMax) from student-chapter-stats", "student_chapter_stats", **inputs)
            add("chart:by_chapter", item, "tooltip_text",
                f"This chapter was worth {fmt_marks(c.chapter_max)} marks in the exam.",
                "student-chapter-stats chapterMax", "chapter_max_marks", **inputs)
    return out


def compute_expected_exam(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    """Rules for the values of ONE exam (exam page, /question, /chapter, /student, details)."""
    out: list[ExpectedValue] = []
    for fn in (expected_exam_page, expected_questions_page, expected_chapters_page,
               expected_students_page, expected_student_details):
        out += fn(ui, src)
    return out


def compute_expected(ui: list[ExtractedValue], src: MarksSource) -> list[ExpectedValue]:
    """Dashboard + one exam's rules (single-exam runs and tests)."""
    return expected_dashboard(ui, src) + compute_expected_exam(ui, src)
