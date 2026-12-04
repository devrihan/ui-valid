"""Command line entry point.

  exam      one exam across every class-section that sat it -> master report.html
  grade     every subject x section of a grade (all their exams) -> report.html
  extract   one subject + grade-section + exam -> report.html
  report    rebuild report.html for a run folder (e.g. after DB credentials are added)
  compare   PostgreSQL comparison as CSV/JSON for a single run folder
  db-check  show DB configuration status; --connect actually tries to connect
  ui        local web page to pick an exam / classes / sections and run it
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

from loam_validator.config import DbSettings, UiSettings
from loam_validator.errors import DatabaseNotConfigured, ValidatorError

# Dashboard + exam Summary are always read; these are the optional extras.
ALL_PAGES = ("analysis", "questions", "chapters", "students", "student_details")


def _safe(label: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in label)


def _new_run_dir(settings: UiSettings, label: str) -> Path:
    return settings.report_dir / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{_safe(label)}"


def _pages(args: argparse.Namespace) -> frozenset[str]:
    pages = {p.strip() for p in args.pages.split(",") if p.strip()}
    unknown = pages - set(ALL_PAGES)
    if unknown:
        raise SystemExit(f"Unknown --pages: {sorted(unknown)}. Choose from {', '.join(ALL_PAGES)}.")
    if args.skip_analysis:
        pages.discard("analysis")
    return frozenset(pages)


def _settings(args: argparse.Namespace) -> UiSettings:
    settings = UiSettings.from_env()
    return dataclasses.replace(settings, headless=False) if args.headed else settings


def _finish_report(run_dir: Path, title: str, open_it: bool, use_db: bool = True) -> Path:
    from loam_validator.report.html import write_report

    out = write_report(run_dir, title, use_db=use_db)
    print(f"\nReport: {out.as_uri()}")
    if open_it:
        webbrowser.open(out.as_uri())
    return out


def cmd_grade(args: argparse.Namespace) -> int:
    from loam_validator import runner
    from loam_validator.ui.auth import login
    from loam_validator.ui.browser import browser_page

    settings = _settings(args)
    opts = runner.RunOptions(pages=_pages(args), max_students=args.max_students,
                             exams=tuple(e.strip() for e in (args.exams or "").split(";") if e.strip()))
    subjects = [s.strip() for s in args.subjects.split(",")] if args.subjects else None
    sections = [s.strip() for s in args.sections.split(",")] if args.sections else None

    run_dir = Path(args.resume) if args.resume else _new_run_dir(settings, f"grade-{args.grade}")
    run_dir.mkdir(parents=True, exist_ok=True)
    plan_file = run_dir / "classes.json"

    if plan_file.exists():
        combos = [runner.Combo(**c) for c in json.loads(plan_file.read_text(encoding="utf-8"))]
        print(f"Resuming {run_dir} — {len(combos)} classes planned.")
    else:
        print(f"Discovering grade {args.grade} classes through the dashboard filters…")
        with browser_page(settings) as page:
            login(page, settings)
            combos = runner.discover_combos(page, args.grade, subjects, sections)
        if not combos:
            print(f"No grade {args.grade} classes are visible to this account.", file=sys.stderr)
            return 3
        plan_file.write_text(json.dumps([dataclasses.asdict(c) for c in combos], indent=2), encoding="utf-8")
    print(f"{len(combos)} classes: " + ", ".join(f"{c.subject} {c.grade_section}" for c in combos))
    print(f"Running with {args.workers} browser(s) in parallel. Output: {run_dir}\n")

    results = runner.run_classes(settings, combos, opts, run_dir, workers=args.workers)
    failed = [r for r in results if r["status"] == "failed"]
    _finish_report(run_dir, f"Grade {args.grade} · LOAM data validation", not args.no_open)
    if failed:
        print(f"{len(failed)} class(es) failed completely — see Run errors in the report.", file=sys.stderr)
    return 0


def cmd_exam(args: argparse.Namespace) -> int:
    """One exam (e.g. 'Preboard 1 2026-27') across every class-section that lists it."""
    from loam_validator import runner
    from loam_validator.report.html import EXAM_PLAN
    from loam_validator.ui.auth import login
    from loam_validator.ui.browser import browser_page

    settings = _settings(args)
    opts = runner.RunOptions(pages=_pages(args), max_students=args.max_students, exams=(args.exam,),
                             missing_exam_ok=True)
    grades = [g.strip() for g in args.grades.split(",")] if args.grades else None
    subjects = [s.strip() for s in args.subjects.split(",")] if args.subjects else None
    sections = [s.strip() for s in args.sections.split(",")] if args.sections else None
    grade_sections = [s.strip() for s in args.grade_sections.split(",") if s.strip()] if args.grade_sections else None

    run_dir = Path(args.resume or args.out or _new_run_dir(settings, f"exam-{args.exam}"))
    run_dir.mkdir(parents=True, exist_ok=True)
    plan_file = run_dir / "classes.json"
    exam_file = run_dir / EXAM_PLAN
    if args.resume and exam_file.exists():
        planned = json.loads(exam_file.read_text(encoding="utf-8")).get("exam")
        if planned != args.exam:
            print(f"{run_dir} is a run for {planned!r}, not {args.exam!r}.", file=sys.stderr)
            return 2
    exam_file.write_text(json.dumps({"exam": args.exam, "grades": grades, "subjects": subjects,
                                     "sections": sections, "grade_sections": grade_sections}, indent=2),
                         encoding="utf-8")

    if plan_file.exists():
        combos = [runner.Combo(**c) for c in json.loads(plan_file.read_text(encoding="utf-8"))]
        print(f"Resuming {run_dir} — {len(combos)} subject-sections planned.")
    else:
        scope = ", ".join(grade_sections) if grade_sections else f"grade {', '.join(grades)}" if grades else "every grade"
        print(f"Discovering {scope} subject-sections through the dashboard filters…")
        with browser_page(settings) as page:
            login(page, settings)
            combos = runner.discover_combos(page, grades, subjects, sections, grade_sections=grade_sections)
        if not combos:
            print("No matching subject-sections are visible to this account.", file=sys.stderr)
            return 3
        plan_file.write_text(json.dumps([dataclasses.asdict(c) for c in combos], indent=2), encoding="utf-8")
    print(f"{len(combos)} subject-sections to check for {args.exam!r}. "
          f"Ones that don't list it are skipped.")
    print(f"Running with {args.workers} browser(s) in parallel. Output: {run_dir}\n")

    results = runner.run_classes(settings, combos, opts, run_dir, workers=args.workers)
    checked = [r for r in results if r["status"] != "no_exam"]
    if results and not checked:
        print(f"No class-section lists {args.exam!r}. Use the exam name exactly as the dashboard shows it, "
              f"e.g. 'Preboard 1 2026-27'.", file=sys.stderr)
    _finish_report(run_dir, f"{args.exam} · LOAM data validation", not args.no_open)
    failed = [r for r in results if r["status"] == "failed"]
    if failed:
        print(f"{len(failed)} subject-section(s) failed completely — see Run errors in the report.", file=sys.stderr)
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    from loam_validator import runner
    from loam_validator.ui import navigation as nav
    from loam_validator.ui.auth import login
    from loam_validator.ui.browser import browser_page

    settings = _settings(args)
    grade, section = nav.parse_grade_section(args.grade_section)
    combo = runner.Combo(args.subject, grade, section)
    opts = runner.RunOptions(pages=_pages(args), max_students=args.max_students, exams=(args.exam,))
    run_dir = _new_run_dir(settings, f"{args.subject}_{args.grade_section}_{args.exam}")

    with browser_page(settings, trace_path=run_dir / "trace.zip" if args.trace else None) as page:
        try:
            session = login(page, settings)
        except ValidatorError as exc:
            run_dir.mkdir(parents=True, exist_ok=True)
            try:
                page.screenshot(path=str(run_dir / "failure.png"), full_page=True)
            except Exception:
                pass
            print(f"ERROR ({type(exc).__name__}): {exc}\nScreenshot: {run_dir / 'failure.png'}", file=sys.stderr)
            return exc.exit_code
        print(f"[ok] login — {session}")
        result = runner.run_combo(page, combo, opts, run_dir, log=lambda m: print(m))

    print(f"\n{result['status'].upper()}: {result['values']} values, {result['errors']} error(s) — "
          f"{run_dir / 'ui_values.csv'}")
    _finish_report(run_dir, f"{args.subject} {args.grade_section} · {args.exam}", not args.no_open)
    return 0 if result["status"] == "done" else 4


def cmd_report(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    if not run_dir.is_dir() or not any(run_dir.rglob("ui_values.json")):
        print(f"No ui_values.json found under {run_dir}.", file=sys.stderr)
        return 1
    from loam_validator.report.html import exam_of_run

    title = args.title or f"{run_dir.name} · LOAM data validation"
    plan = run_dir / "classes.json"
    exam = exam_of_run(run_dir)
    if not args.title and exam:
        title = f"{exam} · LOAM data validation"
    elif not args.title and plan.exists():
        grades = sorted({c["grade"] for c in json.loads(plan.read_text(encoding="utf-8"))})
        title = f"Grade {', '.join(grades)} · LOAM data validation"
    _finish_report(run_dir, title, not args.no_open, use_db=not args.no_db)
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    from loam_validator.compare.comparator import compare, summarize, summarize_by_check
    from loam_validator.compare.expected import compute_expected
    from loam_validator.db.adapter import PostgresAdapter
    from loam_validator.reporting import load_ui_report, write_comparison_report

    ui_path = Path(args.ui_report)
    if ui_path.is_dir():
        ui_path = ui_path / "ui_values.json"
    _, values = load_ui_report(ui_path)
    adapter = PostgresAdapter(DbSettings.from_env())
    meta = {"ui_report": str(ui_path), "ran_at": datetime.now().isoformat(timespec="seconds")}
    try:
        adapter.ensure_configured()
    except DatabaseNotConfigured as exc:
        meta["status"] = "NOT_RUN"
        meta["reason"] = str(exc)
        write_comparison_report(ui_path.parent, [], meta)
        print(f"Database comparison NOT RUN: {exc}", file=sys.stderr)
        return exc.exit_code

    with adapter:
        results = compare(values, compute_expected(values, adapter))
    counts = summarize(results)
    by_check = summarize_by_check(results)
    meta["status"] = "FAIL" if counts.get("FAIL") or counts.get("MISSING_IN_UI") else "PASS"
    meta["counts"] = counts
    meta["by_check"] = by_check
    j, c = write_comparison_report(ui_path.parent, results, meta)
    print(f"{'check':28} {'PASS':>5} {'FAIL':>5} {'MISSING_IN_UI':>14}")
    for name, n in by_check.items():
        print(f"{name:28} {n.get('PASS', 0):>5} {n.get('FAIL', 0):>5} {n.get('MISSING_IN_UI', 0):>14}"
              + ("   (no values in this run)" if not n else ""))
    print(json.dumps(counts, indent=2))
    print(f"  {j}\n  {c}")
    return 0 if meta["status"] == "PASS" else 1


def cmd_ui(args: argparse.Namespace) -> int:
    from loam_validator.webui.server import serve

    serve(port=args.port, open_browser=not args.no_open)
    return 0


def cmd_db_check(args: argparse.Namespace) -> int:
    from loam_validator.db.adapter import PostgresAdapter

    s = DbSettings.from_env()
    missing = s.missing()
    print(f"host={s.host or '-'} port={s.port} db={s.dbname or '-'} user={s.user or '-'} "
          f"password={'set' if s.password else '-'} school_id={s.school_id}")
    if missing:
        print("Not configured. Missing: " + ", ".join(missing))
        return DatabaseNotConfigured.exit_code
    if not args.connect:
        print("Configured. No connection attempted (pass --connect to test it).")
        return 0
    with PostgresAdapter(s) as db:
        cols = db.schema_check()
    tables: dict[str, list[str]] = {}
    for r in cols:
        tables.setdefault(r["table_name"], []).append(r["column_name"])
    for t, c in tables.items():
        print(f"{t}: {', '.join(c)}")
    needed = {
        "student_answer_crops": {"roll_number", "admission_no", "student_name", "student_total_marks",
                                 "student_total_max", "grade", "section", "subject", "exam", "ops_student_id",
                                 "question_number", "question_key", "marks", "max_marks"},
        "question_papers": {"exam", "exam_date", "max_marks", "grade_id", "subject_id"},
        "questions": {"id", "question_paper_id", "question_number", "max_marks", "option_group", "concept_id",
                      "chapter_id"},
        "concepts": {"id", "name", "chapter_id"},
        "chapters": {"id", "name"},
    }
    problems = [f"{t}.{c}" for t, cs in needed.items() for c in sorted(cs - set(tables.get(t, [])))]
    if problems:
        print("MISSING columns the queries rely on: " + ", ".join(problems))
        return 1
    print("Connected; all columns the queries rely on exist.")
    return 0


def _add_run_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--pages", default=",".join(ALL_PAGES),
                   help=f"comma list of extra pages to read (default: all): {','.join(ALL_PAGES)}")
    p.add_argument("--max-students", type=int, default=0,
                   help="student detail pages to open per exam (0 = every student, the default)")
    p.add_argument("--skip-analysis", action="store_true", help="skip the exam Analysis tab")
    p.add_argument("--headed", action="store_true", help="show the browser window(s)")
    p.add_argument("--no-open", action="store_true", help="don't open report.html when done")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="loam_validator", description="LOAM dashboard data validator")
    sub = p.add_subparsers(dest="command", required=True)

    x = sub.add_parser("exam", help="one exam across every class-section -> master report")
    x.add_argument("--exam", required=True, help="exam name as the dashboard lists it, e.g. 'Preboard 1 2026-27'")
    x.add_argument("--grades", help="comma list to limit classes, e.g. 10,12 (default: every grade)")
    x.add_argument("--subjects", help="comma list to limit subjects (default: all offered)")
    x.add_argument("--sections", help="comma list to limit sections, e.g. A,B (default: all)")
    x.add_argument("--grade-sections", help="exact class-sections, e.g. 12-A,12-B,10-C (overrides --grades/--sections)")
    x.add_argument("--workers", type=int, default=2, help="browsers in parallel (default 2)")
    x.add_argument("--resume", help="continue an interrupted run folder")
    x.add_argument("--out", help="run folder to create (default: reports/<timestamp>_exam-<name>)")
    _add_run_options(x)
    x.set_defaults(func=cmd_exam)

    g = sub.add_parser("grade", help="validate every subject x section of a grade")
    g.add_argument("--grade", required=True, help="e.g. 9")
    g.add_argument("--subjects", help="comma list to limit subjects (default: all offered)")
    g.add_argument("--sections", help="comma list to limit sections, e.g. A,B (default: all)")
    g.add_argument("--exams", help="semicolon list to limit exams by name or id (default: every exam listed)")
    g.add_argument("--workers", type=int, default=2, help="browsers in parallel (default 2)")
    g.add_argument("--resume", help="continue an interrupted run folder")
    _add_run_options(g)
    g.set_defaults(func=cmd_grade)

    e = sub.add_parser("extract", help="one subject + grade-section + exam")
    e.add_argument("--subject", required=True, help="as shown in the Subject filter, e.g. Mathematics")
    e.add_argument("--grade-section", required=True, help="as shown in the Grade-Sec filter, e.g. 12-C")
    e.add_argument("--exam", required=True, help="exam name as listed ('Unit Test 1 2026-27') or backend exam id")
    e.add_argument("--trace", action="store_true", help="save a Playwright trace.zip")
    _add_run_options(e)
    e.set_defaults(func=cmd_extract)

    r = sub.add_parser("report", help="rebuild report.html for a run folder")
    r.add_argument("--run", required=True, help="run folder under reports\\")
    r.add_argument("--title", help="report title")
    r.add_argument("--no-db", action="store_true", help="skip the PostgreSQL comparison even if configured")
    r.add_argument("--no-open", action="store_true", help="don't open the report")
    r.set_defaults(func=cmd_report)

    c = sub.add_parser("compare", help="PostgreSQL comparison (CSV/JSON) for a single-exam run folder")
    c.add_argument("--ui-report", required=True, help="run folder or its ui_values.json")
    c.set_defaults(func=cmd_compare)

    u = sub.add_parser("ui", help="local web page: pick exam / classes / sections, run, get the report link")
    u.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765)")
    u.add_argument("--no-open", action="store_true", help="don't open the page in the browser")
    u.set_defaults(func=cmd_ui)

    d = sub.add_parser("db-check", help="show DB config status")
    d.add_argument("--connect", action="store_true", help="actually connect (read-only schema check)")
    d.set_defaults(func=cmd_db_check)
    return p


def main(argv: list[str] | None = None) -> int:
    # Progress lines must appear as they happen, also when output goes to a file.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True, encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ValidatorError as exc:
        print(f"ERROR ({type(exc).__name__}): {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("\nInterrupted. Re-run with --resume <run folder> to continue.", file=sys.stderr)
        return 130
    except Exception:
        traceback.print_exc()
        return 1
