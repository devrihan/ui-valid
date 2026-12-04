"""Build report.html for a run folder.

Every ui_values.json under the run folder is one class (subject x section).
Each is analysed (cross-page checks, display anomalies, run errors, and the
PostgreSQL rules when a database is configured) and the results are embedded
as JSON in a single offline HTML file.

Two layouts:
  * grade / single-class runs -> template.html (subject cards -> class detail)
  * exam runs (exam.json in the run folder) -> master.html
    (class cards -> section cards -> section detail), scoped to that exam.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from loam_validator.analyze import ComboReport, analyze_combo
from loam_validator.config import DbSettings
from loam_validator.reporting import load_ui_report

HERE = Path(__file__).parent
TEMPLATE = HERE / "template.html"
MASTER_TEMPLATE = HERE / "master.html"
STYLE = HERE / "style.css"
EXAM_PLAN = "exam.json"  # written by `exam` runs: {"exam": "<as requested>"}


def _db_source():
    """(adapter or None, status note). Connects only when credentials are configured."""
    settings = DbSettings.from_env()
    if not settings.is_configured:
        return None, "PostgreSQL is not configured, so no database comparison was run. " \
                     "This report shows cross-page checks, display anomalies and run errors."
    from loam_validator.db.adapter import PostgresAdapter

    adapter = PostgresAdapter(settings)
    adapter.connect()
    return adapter, f"Compared against PostgreSQL {settings.host}/{settings.dbname}."


def _exam_label(meta: dict) -> str | None:
    exams = meta.get("exams") or []
    return exams[0]["label"] if exams else None


def collect(run_dir: Path, use_db: bool = True, exam_scoped: bool = False
            ) -> tuple[list[ComboReport], list[dict], bool, str]:
    """(analysed classes, classes skipped because they don't list the exam, db used, db note)."""
    files = sorted(run_dir.rglob("ui_values.json"))
    src, note = _db_source() if use_db else (None, "Database comparison skipped (--no-db).")
    reports, skipped = [], []
    try:
        for f in files:
            meta, values = load_ui_report(f)
            if meta.get("status") == "no_exam":
                c = meta.get("combo") or {}
                skipped.append({"subject": c.get("subject", "?"), "grade": c.get("grade", "?"),
                                "section": c.get("section", "?"),
                                "grade_section": c.get("grade_section", f"{c.get('grade')}-{c.get('section')}")})
                continue
            only = _exam_label(meta) if exam_scoped else None
            r = analyze_combo(values, meta, src, only_exam=only)
            r.folder = str(f.parent)
            reports.append(r)
    finally:
        if src is not None:
            src.close()
    return reports, skipped, src is not None, note


def exam_of_run(run_dir: Path) -> str | None:
    plan = run_dir / EXAM_PLAN
    if not plan.exists():
        return None
    return json.loads(plan.read_text(encoding="utf-8")).get("exam")


def _render(template: Path, title: str, data: dict) -> str:
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (template.read_text(encoding="utf-8")
            .replace("/*__CSS__*/", STYLE.read_text(encoding="utf-8"))
            .replace("/*__DATA__*/", blob)
            .replace("__TITLE__", title))


def write_report(run_dir: Path, title: str, use_db: bool = True) -> Path:
    run_dir = run_dir.resolve()
    exam = exam_of_run(run_dir)
    reports, skipped, db_compared, db_note = collect(run_dir, use_db, exam_scoped=exam is not None)
    data = {
        "title": title,
        "generated_at": datetime.now().strftime("%d %b %Y, %H:%M"),
        "run_dir": str(run_dir),
        "db_compared": db_compared,
        "db_note": db_note,
        "classes": [r.to_dict() for r in reports],
    }
    if exam is not None:
        # The dashboard's display label ('Preboard 1 2026-27'), whatever was typed.
        labels = sorted({e for r in reports for e in r.exams})
        data |= {"exam": labels[0] if len(labels) == 1 else exam, "skipped": skipped}
        html = _render(MASTER_TEMPLATE, title, data)
    else:
        data["grades"] = sorted({r.grade for r in reports}, key=lambda g: (len(g), g))
        html = _render(TEMPLATE, title, data)
    out = run_dir / "report.html"
    out.write_text(html, encoding="utf-8")
    return out
