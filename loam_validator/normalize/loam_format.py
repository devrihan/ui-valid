"""Ports of LOAM's display helpers. Each cites the frontend source it mirrors;
keep them in step with the LOAM repo when its formatting changes."""

from __future__ import annotations

import re

from loam_validator.normalize.jsfmt import js_is_integer, js_number_to_string, js_to_fixed

# ── app/lib/filters.ts : formatExamName / examAcademicYear ──────────────────

_EXAM_TYPE_LABELS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^ANNUALEXAM(?:INATION)?$"), "Annual Exam"),
    (re.compile(r"^MIDTERM(\d*)$"), "Mid Term"),
    (re.compile(r"^UNITTE(?:S|X)T(\d*)$"), "Unit Test"),
    (re.compile(r"^PREBOARD(\d*)$"), "Preboard"),
    (re.compile(r"^HALFYEARLY$"), "Half Yearly"),
    (re.compile(r"^FINALEXAM(?:INATION)?$"), "Final Exam"),
]


def _trailing_year(parts: list[str]) -> tuple[str, int] | None:
    last = parts[-1] if parts else ""
    prev = parts[-2] if len(parts) >= 2 else ""
    m = re.fullmatch(r"(\d{2})-(\d{2})", last)
    if m:
        return f"20{m.group(1)}-{m.group(2)}", 1
    if re.fullmatch(r"\d{2}", last) and re.fullmatch(r"\d{2}", prev) and int(last) == int(prev) + 1:
        return f"20{prev}-{last}", 2
    return None


def _match_exam_type(parts: list[str], end: int) -> tuple[str, str] | None:
    for span in (2, 1):
        if end - span < 1:
            continue
        joined = "".join(parts[end - span:end]).upper()
        key = re.sub(r"[^A-Z0-9]", "", joined)
        for rx, label in _EXAM_TYPE_LABELS:
            m = rx.match(key)
            if m:
                num = m.group(1) if m.re.groups else ""
                return label, num or ""
    return None


def exam_academic_year(exam_id: str) -> str | None:
    hit = _trailing_year(exam_id.split("_"))
    return hit[0] if hit else None


def format_exam_name(exam_id: str | None, year: bool = True) -> str:
    """'11_ACCOUNTANCY_ANNUALEXAMINATION_25-26' -> 'Annual Exam 2025-26'."""
    if not exam_id:
        return "—"
    parts = exam_id.split("_")
    hit_year = _trailing_year(parts)
    if not hit_year or len(parts) < hit_year[1] + 2:
        return exam_id
    end = len(parts) - hit_year[1]
    suffix = f" {hit_year[0]}" if year else ""

    type_parts = "_".join(parts[:end])
    if re.search(r"UT_\d+_Retest$", type_parts, re.IGNORECASE):
        return f"Retest{suffix}"

    hit = _match_exam_type(parts, end)
    if hit:
        label, num = hit
        return f"{label}{' ' + num if num else ''}{suffix}"
    t = parts[end - 1]
    return f"{t[:1].upper()}{t[1:].lower()}{suffix}"


# ── app/lib/questions.ts : formatExamDate ───────────────────────────────────

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def format_exam_date(iso: str | None) -> str | None:
    if not iso:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(iso))
    if not m:
        return str(iso)
    month_idx = int(m.group(2)) - 1
    if not 0 <= month_idx < 12:
        return str(iso)
    return f"{int(m.group(3))} {_MONTHS[month_idx]}, {m.group(1)}"


# ── app/lib/dashboard.ts etc. : fmtMarks / fmt ──────────────────────────────


def fmt_marks(n: float) -> str:
    """Number.isInteger(n) ? String(n) : n.toFixed(2)."""
    return js_number_to_string(n) if js_is_integer(n) else js_to_fixed(n, 2)


# ── app/lib/performance-bands.ts ────────────────────────────────────────────

PERFORMANCE_BANDS = [
    {"label": "Below 40%", "lo": 0, "hi": 40, "phrase": "scored below 40%"},
    {"label": "40–60%", "lo": 40, "hi": 60, "phrase": "scored between 40% and 60%"},
    {"label": "60–80%", "lo": 60, "hi": 80, "phrase": "scored between 60% and 80%"},
    {"label": "80%+", "lo": 80, "hi": 101, "phrase": "scored 80% or above"},
]


def band_index(pct: float) -> int:
    p = max(0.0, pct)
    return 0 if p < 40 else 1 if p < 60 else 2 if p < 80 else 3
