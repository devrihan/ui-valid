"""Database adapter. Constructing it never connects; `connect()` is explicit.

Values are converted the way the backend serialises them: NUMERIC ->
BigDecimal.doubleValue() -> JSON double, i.e. Python float(Decimal).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from loam_validator.config import DbSettings
from loam_validator.db import queries as Q
from loam_validator.errors import DatabaseNotConfigured


@dataclass
class RosterRow:
    roll_number: str
    admission_no: str | None
    total_marks: float | None
    total_max: float | None
    student_name: str | None = None


@dataclass
class ExamInfo:
    exam: str
    exam_date: str | None  # ISO 'YYYY-MM-DD'
    max_marks: float | None


@dataclass
class QuestionStat:
    """One row of question-stats (whole-question grain, from scanned marks)."""
    question_number: float
    students: int
    avg_marks: float | None
    max_marks: float | None
    accuracy: float | None  # ROUND(..., 1) in SQL, as the backend sends it


@dataclass
class PaperQuestion:
    id: int
    question_number: float
    max_marks: float | None
    option_group: str | None
    chapter_name: str | None
    concept: str | None


@dataclass
class ChapterStat:
    chapter: str
    avg_pct: float | None
    chapter_max: float | None
    avg_marks: float | None
    student_exams: int


@dataclass
class StudentChapterStat:
    ops_student_id: str
    admission_no: str | None
    roll_number: str | None
    chapter: str
    got: float
    chapter_max: float


class MarksSource(Protocol):
    """What the comparison layer needs. The real adapter and test fakes implement it."""

    def roster(self, grade: str, section: str, subject: str, exam: str) -> list[RosterRow]: ...

    def exam_info(self, grade: str, subject: str, exam: str) -> ExamInfo | None: ...

    def combos(self, grade: str, subject: str) -> list[dict[str, str]]: ...

    def question_stats(self, grade: str, section: str, subject: str, exam: str) -> list[QuestionStat]: ...

    def paper_questions(self, grade: str, subject: str, exam: str) -> list[PaperQuestion]: ...

    def chapter_stats(self, grade: str, section: str, subject: str, exams: list[str]) -> list[ChapterStat]: ...

    def student_chapter_stats(self, grade: str, section: str, subject: str,
                              exams: list[str]) -> list[StudentChapterStat]: ...


def _num(v: Any) -> float | None:
    if v is None:
        return None
    return float(v) if isinstance(v, (Decimal, int, float)) else float(str(v))


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    return str(v)


class PostgresAdapter:
    def __init__(self, settings: DbSettings):
        self.settings = settings
        self._conn = None

    # ── lifecycle ──
    def ensure_configured(self) -> None:
        missing = self.settings.missing()
        if missing:
            raise DatabaseNotConfigured(
                "PostgreSQL is not configured; set " + ", ".join(missing) + " in .env. "
                "No database comparison was performed."
            )

    def connect(self) -> "PostgresAdapter":
        self.ensure_configured()
        try:
            import psycopg  # installed from requirements-db.txt
        except ImportError as exc:
            raise DatabaseNotConfigured("psycopg is not installed: py -m pip install -r requirements-db.txt") from exc
        s = self.settings
        self._conn = psycopg.connect(
            host=s.host, port=s.port, dbname=s.dbname, user=s.user, password=s.password,
            sslmode=s.sslmode, connect_timeout=10, autocommit=True,
        )
        # Read-only by construction: the validator never writes.
        self._conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        return self

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "PostgresAdapter":
        return self.connect()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── helpers ──
    def _query(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if self._conn is None:
            raise RuntimeError("PostgresAdapter.connect() was not called.")
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [c.name for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def _school_params(self) -> tuple[str, str, dict[str, Any]]:
        sid = self.settings.school_id
        if sid is None:
            return "", "", {}
        return "AND school_id = %(school_id)s", "AND qp.school_id = %(school_id)s", {"school_id": sid}

    def _scoped(self, sql: str) -> tuple[str, dict[str, Any]]:
        """Fill every school placeholder a query may contain."""
        school, school_qp, extra = self._school_params()
        school_qp2 = school_qp.replace("qp.", "qp2.")
        return sql.format(school=school, school_qp=school_qp, school_qp2=school_qp2), extra

    # ── MarksSource ──
    def roster(self, grade: str, section: str, subject: str, exam: str) -> list[RosterRow]:
        school, _, extra = self._school_params()
        rows = self._query(Q.ROSTER.format(school=school),
                           {"grade": grade, "section": section, "exam": exam, "subject": subject, **extra})
        return [RosterRow(str(r["roll_number"]), r["admission_no"], _num(r["total_marks"]), _num(r["total_max"]),
                          r["student_name"]) for r in rows]

    def exam_info(self, grade: str, subject: str, exam: str) -> ExamInfo | None:
        _, school_qp, extra = self._school_params()
        rows = self._query(Q.EXAM_INFO.format(school_qp=school_qp),
                           {"grade": grade, "subject": subject, "exam": exam, **extra})
        if not rows:
            return None
        r = rows[0]
        return ExamInfo(exam=r["exam"], exam_date=_iso(r["exam_date"]), max_marks=_num(r["max_marks"]))

    def exam_sections(self) -> list[dict[str, str]]:
        """Distinct (grade, section, exam) rows for the account's school."""
        school, _, extra = self._school_params()
        return self._query(Q.EXAM_SECTIONS.format(school=school), extra)

    def combos(self, grade: str, subject: str) -> list[dict[str, str]]:
        school, _, extra = self._school_params()
        gate = Q.SCHOOL1_GATE if self.settings.school_id == 1 else ""
        return self._query(Q.COMBOS.format(school=school, gate=gate), {"grade": grade, "subject": subject, **extra})

    def question_stats(self, grade: str, section: str, subject: str, exam: str) -> list[QuestionStat]:
        sql, extra = self._scoped(Q.QUESTION_STATS)
        rows = self._query(sql, {"grade": grade, "section": section, "subject": subject, "exam": exam, **extra})
        return [QuestionStat(float(r["question_number"]), int(r["students"]), _num(r["avg_marks"]),
                             _num(r["max_marks"]), _num(r["accuracy"])) for r in rows]

    def paper_questions(self, grade: str, subject: str, exam: str) -> list[PaperQuestion]:
        sql, extra = self._scoped(Q.PAPER_QUESTIONS)
        rows = self._query(sql, {"grade": grade, "subject": subject, "exam": exam, **extra})
        return [PaperQuestion(int(r["id"]), float(r["question_number"]), _num(r["max_marks"]), r["option_group"],
                              r["chapter_name"], r["concept"]) for r in rows]

    def chapter_stats(self, grade: str, section: str, subject: str, exams: list[str]) -> list[ChapterStat]:
        sql, extra = self._scoped(Q.CHAPTER_STATS)
        rows = self._query(sql, {"grade": grade, "section": section, "subject": subject, "exams": list(exams), **extra})
        return [ChapterStat(r["chapter"], _num(r["avg_pct"]), _num(r["chapter_max"]), _num(r["avg_marks"]),
                            int(r["student_exams"] or 0)) for r in rows]

    def student_chapter_stats(self, grade: str, section: str, subject: str,
                              exams: list[str]) -> list[StudentChapterStat]:
        sql, extra = self._scoped(Q.STUDENT_CHAPTER_STATS)
        rows = self._query(sql, {"grade": grade, "section": section, "subject": subject, "exams": list(exams), **extra})
        return [StudentChapterStat(str(r["ops_student_id"]), r["admission_no"],
                                   None if r["roll_number"] is None else str(r["roll_number"]),
                                   r["chapter"], _num(r["got"]) or 0.0, _num(r["chapter_max"]) or 0.0) for r in rows]

    def schema_check(self) -> list[dict[str, Any]]:
        return self._query(Q.SCHEMA_CHECK, {})
