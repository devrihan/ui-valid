"""Turn one class's extracted values into report issues.

Per class (subject x grade-section): cross-page checks for every exam, the
PostgreSQL rules when a database is available, display anomalies found while
extracting, and run errors. No UI or browser code here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from loam_validator.compare.comparator import compare
from loam_validator.compare.consistency import PAGE_LABEL, component_label, cross_page_checks
from loam_validator.compare.expected import compute_expected_exam, expected_dashboard
from loam_validator.db.adapter import MarksSource
from loam_validator.models import CHECKS, ComparisonResult, ExtractedValue

# Bookkeeping values the extractor records when the page itself looks wrong.
ANOMALY_FIELDS = {
    "duplicate_labels": "Chart repeats category labels",
    "duplicate_rows": "Table repeats row keys",
    "stale_rows": "Rows from earlier pages stay on screen after paging",
    "tooltip_error": "Chart tooltip could not be read",
    "pagination_warning": "Table pagination repeated a page",
    "error": "Value could not be read",
}

# Dashboard components with one row per exam. In an exam-scoped report only the
# requested exam's rows are kept; the dashboard's all-exams charts (By Chapter,
# By Student) and other exams' rows are left out.
PER_EXAM_DASHBOARD = ("assessment_table", "assessment_cards", "chart:by_exam")

KIND = {
    ("db", "FAIL"): "Database mismatch",
    ("db", "MISSING_IN_UI"): "Missing on page",
    ("cross_page", "FAIL"): "Pages disagree",
}


@dataclass
class Issue:
    group: str  # one of CHECKS, or 'display_anomaly' / 'run_error'
    kind: str
    exam: str | None
    where: str
    item: str
    field: str
    shown: str | None
    expected: str | None
    other_where: str = ""
    note: str = ""
    rule: str = ""


@dataclass
class ComboReport:
    subject: str
    grade: str
    section: str
    status: str  # done | partial | failed
    exams: list[str]
    values: int
    db_compared: bool
    checks: dict[str, dict[str, int]] = field(default_factory=dict)  # group -> {compared, failed}
    issues: list[Issue] = field(default_factory=list)
    folder: str = ""  # where this class's ui_values.json and screenshots are

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["grade_section"] = f"{self.grade}-{self.section}"
        return d


def _exam_groups(values: list[ExtractedValue]) -> dict[str, list[ExtractedValue]]:
    out: dict[str, list[ExtractedValue]] = {}
    for v in values:
        if v.page != "dashboard" and v.context.exam_id:
            out.setdefault(v.context.exam_id, []).append(v)
    return out


def _issue_from_result(r: ComparisonResult) -> Issue:
    if r.source == "cross_page":
        # where = "Page · component · item · field"
        *_, item, fld = r.where.split(" · ")
        where = " · ".join(r.where.split(" · ")[:-2])
    else:
        # key = page|component|item|field, and an item may itself contain '|'
        parts = r.key.split("|")
        page, comp, fld = parts[0], parts[1], parts[-1]
        item = "|".join(parts[2:-1])
        where = f"{PAGE_LABEL.get(page, page)} · {component_label(comp)}"
    return Issue(
        group=r.check or "other",
        kind=KIND.get((r.source, r.status), r.status),
        exam=r.context.get("exam_label"),
        where=where,
        item=item,
        field=fld,
        shown=r.ui_text,
        expected=r.expected_text,
        other_where=r.other_where or ("PostgreSQL" if r.source == "db" else ""),
        note=r.note,
        rule=r.rule or "",
    )


def _dashboard_in_scope(page: str, component: str, item: str, only_exam: str | None) -> bool:
    """True unless this is a dashboard value outside the exam the report is about."""
    if only_exam is None or page != "dashboard":
        return True
    # '_table' / '_chart' are the component's own bookkeeping (e.g. repeated rows).
    return component in PER_EXAM_DASHBOARD and (item == only_exam or item.startswith("_"))


def analyze_combo(values: list[ExtractedValue], meta: dict[str, Any], src: MarksSource | None,
                  only_exam: str | None = None) -> ComboReport:
    """`only_exam` (an exam display label, e.g. 'Preboard 1 2026-27') limits the
    dashboard part of the report to that exam's rows."""
    combo = meta.get("combo") or {}
    first = values[0].context if values else None
    report = ComboReport(
        subject=combo.get("subject") or (first.subject if first else "?"),
        grade=combo.get("grade") or (first.grade if first else "?"),
        section=combo.get("section") or (first.section if first else "?"),
        status=meta.get("status", "done"),
        exams=[e["label"] for e in meta.get("exams", [])] or sorted(
            {v.context.exam_label for v in values if v.context.exam_label}),
        values=len(values),
        db_compared=src is not None,
    )
    dashboard = [v for v in values if v.page == "dashboard"]
    results: list[ComparisonResult] = []
    for exam_values in _exam_groups(values).values():
        results += cross_page_checks(exam_values, dashboard)
    if src is not None:
        results += compare(dashboard, expected_dashboard(dashboard, src))
        for exam_values in _exam_groups(values).values():
            results += compare(exam_values, compute_expected_exam(exam_values, src))

    if only_exam is not None:
        def in_scope(r: ComparisonResult) -> bool:
            page, comp, *rest = r.key.split("|")
            return _dashboard_in_scope(page, comp, "|".join(rest[:-1]), only_exam)
        results = [r for r in results if in_scope(r)]

    checks: dict[str, dict[str, int]] = {c: {"compared": 0, "failed": 0} for c in CHECKS}
    for r in results:
        if r.status == "NO_DB_RULE" or not r.check:
            continue
        bucket = checks.setdefault(r.check, {"compared": 0, "failed": 0})
        bucket["compared"] += 1
        if r.status != "PASS":
            bucket["failed"] += 1
            report.issues.append(_issue_from_result(r))

    anomalies = 0
    for v in values:
        if v.field in ANOMALY_FIELDS and _dashboard_in_scope(v.page, v.component, v.item, only_exam):
            anomalies += 1
            report.issues.append(Issue(
                group="display_anomaly", kind=ANOMALY_FIELDS[v.field], exam=v.context.exam_label,
                where=f"{PAGE_LABEL.get(v.page, v.page)} · {component_label(v.component)}", item=v.item.split("|")[0].strip("_") or "—",
                field=v.field, shown=v.display_text, expected=None,
                note=v.extra.get("table_title", "") if isinstance(v.extra, dict) else "",
            ))
    checks["display_anomaly"] = {"compared": anomalies, "failed": anomalies}

    errors = meta.get("errors", [])
    for e in errors:
        report.issues.append(Issue(group="run_error", kind="Run error", exam=e.get("exam"), where=e.get("step", ""),
                                   item=e.get("exam") or "class", field="", shown=None, expected=None,
                                   note=e.get("error", ""), other_where=e.get("url", "")))
    checks["run_error"] = {"compared": len(errors), "failed": len(errors)}
    report.checks = checks
    return report
