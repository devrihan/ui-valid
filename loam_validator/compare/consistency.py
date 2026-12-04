"""Cross-page checks: the same number shown on two UI pages must agree.

These need no database. The pages compute their values on different paths
(e.g. /question reads live question-stats, the exam Analysis tab reads the
precomputed section-rm snapshot), so a disagreement means one of them is
stale or wrong. Each side is compared at the precision it is displayed with:
the tolerance is half a display unit per side (plus 0.05 when a side was
already rounded to 1 decimal upstream), so display rounding alone never
fails a check — DB checks are the exact ones.
"""

from __future__ import annotations

import re
from dataclasses import asdict

from loam_validator.models import ComparisonResult, ExtractedValue
from loam_validator.normalize.parse import clean, parse_display

PAGE_LABEL = {
    "dashboard": "Exams dashboard",
    "exam": "Exam page",
    "questions": "/question",
    "chapters": "/chapter",
    "students": "/student",
    "student_detail": "Student detail",
}

COMPONENT_LABEL = {
    "assessment_table": "Exam table",
    "assessment_cards": "Exam cards",
    "chart:by_exam": "By Exam chart",
    "chart:by_chapter": "By Chapter chart",
    "chart:by_student": "By Student chart",
    "card:section_average": "Section average card",
    "question_page": "Questions table",
    "chapter_page": "Chapters table",
    "student_page": "Students table",
}

_DUP = re.compile(r"\s+\(#\d+\)$")


def component_label(comp: str) -> str:
    """'analysis:by_question:table:…' -> 'Analysis tab · By Question table'."""
    if comp in COMPONENT_LABEL:
        return COMPONENT_LABEL[comp]
    parts = comp.split(":")
    if parts[0] == "analysis" and len(parts) > 2:
        tab = parts[2] if parts[1] == "chart" else parts[1]
        kind = "chart" if parts[1] == "chart" else "table"
        return f"Analysis tab · {tab.replace('by_', 'By ').replace('_', ' ').title()} {kind}"
    if parts[0] == "summary" and len(parts) > 2:
        return "Summary tab · " + parts[-1].replace("_", " ").capitalize()
    return comp


def _base(item: str) -> str:
    return _DUP.sub("", item)


def _norm(text: str) -> str:
    return clean(text).casefold()


def _num(text: str) -> float | None:
    m = re.search(r"[+-]?\d+(?:\.\d+)?", text or "")
    return float(m.group()) if m else None


def _decimals(text: str) -> int:
    m = re.search(r"\d+\.(\d+)", text or "")
    return len(m.group(1)) if m else 0


def _close(a: float, a_dec: int, b: float, b_dec: int, pre_rounded: float = 0.0) -> bool:
    tol = 0.5 * 10 ** -a_dec + 0.5 * 10 ** -b_dec + pre_rounded + 1e-9
    return abs(a - b) <= tol


class _Index:
    """UI values of one exam, addressable by (page, component-prefix, item, field)."""

    def __init__(self, values: list[ExtractedValue]):
        self.values = values

    def find(self, page: str, comp: str, field: str, prefix: bool = False) -> list[ExtractedValue]:
        return [v for v in self.values if v.page == page and v.field == field and not v.item.startswith("_")
                and (v.component.startswith(comp) if prefix else v.component == comp)]

    def by_base_item(self, page: str, comp: str, field: str, prefix: bool = False,
                     key=_norm) -> dict[str, list[ExtractedValue]]:
        out: dict[str, list[ExtractedValue]] = {}
        for v in self.find(page, comp, field, prefix):
            out.setdefault(key(_base(v.item)), []).append(v)
        return out


def _where(v: ExtractedValue) -> str:
    return f"{PAGE_LABEL.get(v.page, v.page)} · {component_label(v.component)} · {v.item} · {v.field}"


def _result(check: str, a: ExtractedValue, b_text: str, b_where: str, ok: bool, note: str,
            key_suffix: str = "") -> ComparisonResult:
    return ComparisonResult(
        key=f"cross|{check}|{a.page}|{a.item}|{a.field}{key_suffix}",
        status="PASS" if ok else "FAIL",
        ui_text=a.display_text,
        expected_text=b_text,
        rule="same value on two pages (display rounding tolerated)",
        note=note,
        context=asdict(a.context),
        check=check,
        source="cross_page",
        where=_where(a),
        other_where=b_where,
    )


def _pair(results: list[ComparisonResult], check: str, a: ExtractedValue, others: list[ExtractedValue],
          equal) -> None:
    """Compare `a` against the counterpart(s) on the other page."""
    if not others:
        return
    if len(others) > 1:
        texts = ", ".join(o.display_text for o in others)
        results.append(_result(check, a, texts, _where(others[0]), False,
                               f"the other page shows {len(others)} different rows for {_base(others[0].item)}: {texts}"))
        return
    b = others[0]
    ok, note = equal(a.display_text, b.display_text)
    results.append(_result(check, a, b.display_text, _where(b), ok, note))


# ── value comparators ───────────────────────────────────────────────────────


def _pct_equal(pre_a: float = 0.0, pre_b: float = 0.0):
    def eq(a: str, b: str):
        x, y = _num(a), _num(b)
        if x is None or y is None:
            return clean(a) == clean(b), ""
        ok = _close(x, _decimals(a), y, _decimals(b), pre_a + pre_b)
        return ok, "" if ok else f"differ by {abs(x - y):g} points"
    return eq


def _text_equal(a: str, b: str):
    ok = _norm(a) == _norm(b)
    return ok, "" if ok else "different text"


def _number_equal(a: str, b: str):
    x, y = _num(a), _num(b)
    ok = x is not None and y is not None and x == y
    return ok, "" if ok else "different number"


def _ratio_equal(a: str, b: str):
    pa, pb = parse_display(a), parse_display(b)
    if pa.get("kind") != "ratio" or pb.get("kind") != "ratio":
        return clean(a) == clean(b), ""
    ta, tb = a.split("/"), b.split("/")
    ok = (_close(pa["got"], _decimals(ta[0]), pb["got"], _decimals(tb[0]))
          and _close(pa["max"], _decimals(ta[1]), pb["max"], _decimals(tb[1])))
    return ok, "" if ok else "different marks"


# ── checks ──────────────────────────────────────────────────────────────────


def _questions_vs_analysis(ix: _Index, out: list[ComparisonResult]) -> None:
    """/question vs exam Analysis question table: avg, marks, chapter, concept."""
    comp = "analysis:by_question:table:"
    for field, check, eq in (
        ("Class avg", "question_stats", _pct_equal(pre_a=0.05)),  # /question rounds a 1-dp SQL value
        ("Marks", "question_max_marks", _number_equal),
        ("Chapter", "question_mapping", _text_equal),
        ("Concept", "question_mapping", _text_equal),
    ):
        other = ix.by_base_item("exam", comp, field, prefix=True)
        for a in ix.find("questions", "question_page", field):
            _pair(out, check, a, other.get(_norm(a.item), []), eq)


def _chapters_vs_analysis(ix: _Index, out: list[ComparisonResult]) -> None:
    """/chapter vs exam Analysis chapter table + chart: average and max marks."""
    table = ix.by_base_item("exam", "analysis:by_chapter:table:", "Class avg", prefix=True)
    chart = ix.by_base_item("exam", "analysis:chart:by_chapter", "tooltip_value")
    chart_text = ix.by_base_item("exam", "analysis:chart:by_chapter", "tooltip_text")
    for a in ix.find("chapters", "chapter_page", "Class average"):
        m = re.search(r"\(([\d.]+)%\)|^([\d.]+)%$", a.display_text)
        pct_text = (m.group(1) or m.group(2)) + "%" if m else a.display_text
        shadow = ExtractedValue(a.page, a.component, a.item, a.field, pct_text, a.source, a.url, a.context, a.extra)
        key = _norm(a.item)
        _pair(out, "chapter_average", shadow, table.get(key, []), _pct_equal())
        if chart.get(key):
            res: list[ComparisonResult] = []
            _pair(res, "chapter_average", shadow, chart[key], _pct_equal())
            for r in res:
                r.key += "|chart"
            out.extend(res)
    for a in ix.find("chapters", "chapter_page", "Max marks"):
        texts = chart_text.get(_norm(a.item), [])
        worth = []
        for t in texts:
            m = re.search(r"worth ([\d.]+) marks", t.display_text)
            if m:
                worth.append(ExtractedValue(t.page, t.component, t.item, "worth (tooltip)", m.group(1), t.source,
                                            t.url, t.context, t.extra))
        _pair(out, "chapter_max_marks", a, worth, _number_equal)


def _students_vs_analysis(ix: _Index, out: list[ComparisonResult]) -> None:
    """/student vs exam Analysis student table: score, strongest, weakest."""
    comp = "analysis:by_student:table:"
    for field, check, eq in (
        ("Score", "individual_student_marks", _ratio_equal),
        ("Strongest", "student_chapter_stats", _text_equal),
        ("Weakest", "student_chapter_stats", _text_equal),
    ):
        other = ix.by_base_item("exam", comp, field, prefix=True)
        for a in ix.find("students", "student_page", field):
            _pair(out, check, a, other.get(_norm(a.item), []), eq)


def _students_vs_detail(ix: _Index, out: list[ComparisonResult]) -> None:
    """/student Strongest/Weakest vs the student's own By Chapter chart."""
    per_student: dict[str, dict[str, tuple[float, ExtractedValue]]] = {}
    for v in ix.find("student_detail", "chart:by_chapter", "tooltip_value"):
        roll, _, chapter = v.item.partition("|")
        p = parse_display(v.display_text)
        if p.get("kind") == "ratio" and p["max"] > 0:
            per_student.setdefault(roll, {})[chapter] = (100 * p["got"] / p["max"], v)
    for field, pick in (("Strongest", max), ("Weakest", min)):
        for a in ix.find("students", "student_page", field):
            chapters = per_student.get(a.item)
            if not chapters:
                continue
            best = pick(p for p, _ in chapters.values())
            tied = sorted(c for c, (p, _) in chapters.items() if abs(p - best) < 1e-9)
            ok = any(_norm(c) == _norm(a.display_text) for c in tied)
            detail = ", ".join(f"{c} {v.display_text}" for c, (_, v) in chapters.items())
            out.append(ComparisonResult(
                key=f"cross|student_chapter_stats|detail|{a.item}|{field}",
                status="PASS" if ok else "FAIL",
                ui_text=a.display_text,
                expected_text=" or ".join(tied),
                rule=f"{field.lower()} chapter by got/max on the student's By Chapter chart",
                note="" if ok else f"student detail chart: {detail}",
                context=asdict(a.context), check="student_chapter_stats", source="cross_page",
                where=_where(a), other_where=f"Student detail · By Chapter chart · roll {a.item}",
            ))


def _card_vs_dashboard(ix: _Index, dashboard: list[ExtractedValue], out: list[ComparisonResult]) -> None:
    """Exam Section average card vs the dashboard's Class average for the same exam."""
    cards = ix.find("exam", "card:section_average", "value")
    if not cards:
        return
    card = cards[0]
    p = parse_display(card.display_text)
    if p.get("kind") != "ratio" or not p["max"]:
        return
    label = card.context.exam_label
    rows = [v for v in dashboard if v.component == "assessment_table" and v.field == "Class average"
            and v.item == label]
    if not rows:
        return
    d = parse_display(rows[0].display_text)
    if d.get("kind") != "marks_pct":
        return
    avg_text = card.display_text.split("/")[0]
    pct = 100 * p["got"] / p["max"]
    ok_avg = _close(p["got"], _decimals(avg_text), d["marks"], 0)
    ok_pct = _close(pct, 2, d["pct"], 0, 0.01)
    note = "" if ok_avg and ok_pct else (
        f"card {card.display_text} = {pct:.2f}%; dashboard shows {rows[0].display_text}")
    out.append(ComparisonResult(
        key="cross|section_average|exam|Section average|value", status="PASS" if ok_avg and ok_pct else "FAIL",
        ui_text=card.display_text, expected_text=rows[0].display_text,
        rule="card average and % vs dashboard 'avg (pct%)' (display rounding tolerated)", note=note,
        context=asdict(card.context), check="section_average", source="cross_page",
        where=_where(card), other_where=_where(rows[0]),
    ))


def cross_page_checks(exam_values: list[ExtractedValue], dashboard: list[ExtractedValue]) -> list[ComparisonResult]:
    """All cross-page checks for one exam's values (plus its combo's dashboard)."""
    ix = _Index(exam_values)
    out: list[ComparisonResult] = []
    _questions_vs_analysis(ix, out)
    _chapters_vs_analysis(ix, out)
    _students_vs_analysis(ix, out)
    _students_vs_detail(ix, out)
    _card_vs_dashboard(ix, dashboard, out)
    return out
