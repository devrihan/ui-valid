"""Shared record types passed between the UI, normalization and comparison layers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class FilterContext:
    """What was selected in the UI when a value was read."""

    subject: str
    grade: str
    section: str
    exam_label: str | None = None
    # Backend exam id, read from the exam link the UI rendered (never guessed).
    exam_id: str | None = None

    @property
    def grade_section(self) -> str:
        return f"{self.grade}-{self.section}"


@dataclass
class ExtractedValue:
    """One value exactly as the frontend rendered it."""

    page: str  # 'dashboard' | 'exam'
    component: str  # e.g. 'assessment_table', 'chart:by_exam', 'card:section_average'
    item: str  # row / category key (exam name, band label, Q1 ...)
    field: str  # column name, 'tooltip_value', 'tooltip_text', ...
    display_text: str
    source: str  # 'table_cell' | 'chart_tooltip' | 'chart_axis' | 'card' | 'header'
    url: str
    context: FilterContext
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return make_key(self.page, self.component, self.item, self.field)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ExtractedValue":
        ctx = FilterContext(**d["context"])
        return cls(
            page=d["page"],
            component=d["component"],
            item=d["item"],
            field=d["field"],
            display_text=d["display_text"],
            source=d["source"],
            url=d["url"],
            context=ctx,
            extra=d.get("extra") or {},
        )


def make_key(page: str, component: str, item: str, field_name: str) -> str:
    return f"{page}|{component}|{item}|{field_name}"


# The data checks the validator reports on. Every ExpectedValue names one.
CHECKS = (
    "individual_student_marks",
    "section_average",
    "chapter_average",
    "question_stats",
    "student_chapter_stats",
    "chapter_max_marks",
    "question_max_marks",
    "question_mapping",
    "exam_overview",  # dashboard exam list: max marks, dates, score bands
)


@dataclass
class ExpectedValue:
    """A value computed from PostgreSQL rows using the frontend's formatting rules."""

    key: str
    display_text: str
    rule: str  # which frontend code path this mirrors
    inputs: dict[str, Any] = field(default_factory=dict)
    check: str = "exam_overview"


@dataclass
class ComparisonResult:
    key: str
    status: str  # PASS | FAIL | MISSING_IN_UI | NO_DB_RULE | NOT_RUN
    ui_text: str | None
    expected_text: str | None
    rule: str | None = None
    note: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    check: str = ""
    # 'db' = UI vs PostgreSQL; 'cross_page' = the same number on two UI pages
    source: str = "db"
    # where the UI value was read, and (cross_page) where the other one was
    where: str = ""
    other_where: str = ""
