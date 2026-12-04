"""Class-wide runs: discover every subject x section of a grade (or of every
grade) through the dashboard's own dropdowns, then extract each class: all its
exams, or only the requested ones.

One class = one folder under <run>/classes/ with its own ui_values.json, so
an interrupted run resumes where it stopped (--resume).
"""

from __future__ import annotations

import json
import re
import time
import multiprocessing as mp
import queue
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from playwright.sync_api import Page

from loam_validator.config import UiSettings
from loam_validator.errors import NavigationError
from loam_validator.models import ExtractedValue, FilterContext
from loam_validator.reporting import write_ui_report
from loam_validator.ui import navigation as nav
from loam_validator.ui import selectors as S
from loam_validator.ui.extract import (
    extract_chapters_page,
    extract_dashboard,
    extract_exam_page,
    extract_questions_page,
    extract_student_details,
    extract_students_page,
)

Log = Callable[[str], None]


@dataclass(frozen=True)
class Combo:
    subject: str
    grade: str
    section: str

    @property
    def grade_section(self) -> str:
        return f"{self.grade}-{self.section}"

    @property
    def slug(self) -> str:
        return re.sub(r"[^A-Za-z0-9]+", "_", f"{self.subject}_{self.grade_section}").strip("_")


@dataclass
class RunOptions:
    pages: frozenset[str]
    max_students: int = 0
    exams: tuple[str, ...] = ()  # names or ids; empty = every exam the dashboard lists
    # Exam-wide runs: a class that doesn't list the requested exam is recorded as
    # "no_exam" (it didn't sit it) instead of as a run error.
    missing_exam_ok: bool = False


def discover_combos(page: Page, grade: str | list[str] | None, subjects: list[str] | None = None,
                    sections: list[str] | None = None, log: Log = print,
                    grade_sections: list[str] | None = None) -> list[Combo]:
    """Every (subject, grade-section) the account can open, read from the Subject
    and Grade-Sec dropdowns (the Grade-Sec list follows the subject). `grade` is
    one grade, a list of grades, or None for every grade. `grade_sections`
    ('12-A', '10-B') picks exact class-sections and overrides grade/sections."""
    exact = {gs.strip().casefold() for gs in grade_sections} if grade_sections else None
    if exact:
        grade = sorted({gs.split("-")[0] for gs in exact})
    grades = None if grade is None else {str(g) for g in ([grade] if isinstance(grade, (str, int)) else grade)}
    grade_note = "any grade" if grades is None else "grade " + ", ".join(sorted(grades))
    nav.open_exams_dashboard(page)
    nav.wait_settled(page)
    all_subjects = nav.list_filter_options(page, S.FILTER_SUBJECT)
    wanted = [s for s in all_subjects if not subjects or s.casefold() in {x.casefold() for x in subjects}]
    if subjects and not wanted:
        raise NavigationError(f"None of {subjects} is offered by the Subject filter. Offered: {all_subjects}")
    combos: list[Combo] = []
    for subject in wanted:
        nav.select_filter(page, S.FILTER_SUBJECT, subject)
        nav.wait_settled(page)
        pairs = nav.list_filter_options(page, S.FILTER_GRADE_SECTION)
        found = []
        for pair in pairs:
            g, _, sec = pair.partition("-")
            if exact is not None:
                keep = pair.strip().casefold() in exact
            else:
                keep = (grades is None or g in grades) and (not sections or sec.casefold() in {x.casefold() for x in sections})
            if keep:
                combos.append(Combo(subject, g, sec))
                found.append(pair)
        log(f"  {subject}: {', '.join(found) if found else '(no ' + grade_note + ' sections)'}")
    return combos


def _exams_on_dashboard(values: list[ExtractedValue]) -> list[tuple[str, str]]:
    out: dict[str, str] = {}
    for v in values:
        if v.component == "assessment_table" and v.extra.get("exam_id"):
            out.setdefault(v.extra["exam_id"], v.item)
    return [(name, exam_id) for exam_id, name in out.items()]


def run_combo(page: Page, combo: Combo, opts: RunOptions, out_dir: Path, log: Log = print) -> dict:
    """Extract one class: dashboard once, then every selected exam's pages.
    A failing exam is recorded and the next one is tried; the folder always
    gets a ui_values.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    values: list[ExtractedValue] = []
    errors: list[dict] = []
    exams_meta: list[dict] = []
    ctx = FilterContext(subject=combo.subject, grade=combo.grade, section=combo.section)

    def fail(step: str, exc: Exception, exam: str | None = None) -> None:
        errors.append({"step": step, "exam": exam, "error": f"{type(exc).__name__}: {exc}", "url": page.url})
        try:
            page.screenshot(path=str(out_dir / f"failure_{len(errors)}.png"), full_page=True)
        except Exception:
            pass
        log(f"    ! {step}{' (' + exam + ')' if exam else ''}: {type(exc).__name__}: {str(exc)[:200]}")

    try:
        nav.open_exams_dashboard(page)
        nav.wait_settled(page)
        nav.apply_dashboard_filters(page, combo.subject, combo.grade_section)
        values += extract_dashboard(page, ctx)
        page.screenshot(path=str(out_dir / "dashboard.png"), full_page=True)
    except Exception as exc:
        fail("dashboard", exc)

    exams = _exams_on_dashboard(values)
    no_exam = False
    if opts.exams:
        exams = [(n, i) for n, i in exams if any(nav.exam_matches(n, i, w) for w in opts.exams)]
        if not exams and not errors and opts.missing_exam_ok:
            no_exam = True
            log(f"    {', '.join(opts.exams)} is not listed for this class; skipped.")
        elif not exams and not errors:
            fail("select exam", NavigationError(
                f"None of {list(opts.exams)} is listed for {combo.subject} {combo.grade_section}. "
                f"Listed: {[n for n, _ in _exams_on_dashboard(values)]}"))

    for name, exam_id in exams:
        step = "open exam"
        t0 = time.monotonic()
        before = len(values)
        try:
            nav.open_exams_dashboard(page)
            nav.wait_settled(page)
            nav.apply_dashboard_filters(page, combo.subject, combo.grade_section)
            exam_ctx = nav.open_exam(page, ctx, exam_id)
            step = "exam page"
            values += extract_exam_page(page, exam_ctx, include_analysis="analysis" in opts.pages)
            if "questions" in opts.pages:
                step = "/question"
                nav.open_questions_page(page, exam_ctx)
                values += extract_questions_page(page, exam_ctx)
            if "chapters" in opts.pages:
                step = "/chapter"
                nav.open_chapters_page(page, exam_ctx)
                values += extract_chapters_page(page, exam_ctx)
            if "students" in opts.pages or "student_details" in opts.pages:
                step = "/student"
                nav.open_students_page(page, exam_ctx)
                values += extract_students_page(page, exam_ctx)
                if "student_details" in opts.pages:
                    step = "student detail"
                    values += extract_student_details(page, exam_ctx, opts.max_students,
                                                      lambda: nav.back_to_students(page, exam_ctx))
            exams_meta.append({"label": name, "id": exam_id, "status": "done"})
            log(f"    {name}: {len(values) - before} values ({time.monotonic() - t0:.0f}s)")
        except Exception as exc:
            exams_meta.append({"label": name, "id": exam_id, "status": "failed"})
            fail(step, exc, name)

    status = "no_exam" if no_exam else "failed" if not values else "partial" if errors else "done"
    meta = {
        "combo": asdict(combo) | {"grade_section": combo.grade_section},
        "status": status,
        "exams": exams_meta,
        "errors": errors,
        "seconds": round(time.monotonic() - started),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    write_ui_report(out_dir, values, meta)
    return {"combo": asdict(combo), "status": status, "values": len(values), "errors": len(errors),
            "exams": len(exams_meta), "seconds": meta["seconds"], "dir": str(out_dir)}


# Keycloak's brute-force protection rejects logins of one user that arrive at
# the same moment ("Invalid user credentials" with the right password). So each
# worker logs in ONCE, logins are serialised across workers, and spaced apart.
LOGIN_GAP_SECONDS = 6.0


def _signed_in(page: Page) -> bool:
    """True when the app accepts this browser's session (no bounce to /login)."""
    try:
        page.goto(S.DASHBOARD_PATH, wait_until="domcontentloaded")
        page.wait_for_timeout(500)
        if urlparse(page.url).path == S.LOGIN_PATH:
            # The login page silently renews an expired token from the refresh
            # token and redirects back when it can.
            page.wait_for_url(lambda u: urlparse(u).path != S.LOGIN_PATH, timeout=8000)
        return urlparse(page.url).path != S.LOGIN_PATH
    except Exception:
        return False


def _ensure_session(page: Page, settings: UiSettings, lock, last_login, fresh: bool) -> None:
    from loam_validator.ui.auth import login

    if not fresh and _signed_in(page):
        return
    with lock:
        wait = LOGIN_GAP_SECONDS - (time.time() - last_login.value)
        if wait > 0:
            time.sleep(wait)
        try:
            login(page, settings)
        finally:
            last_login.value = time.time()


def _failed_result(combo: Combo, out_dir: str, step: str, exc: Exception, url: str) -> dict:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    meta = {"combo": asdict(combo) | {"grade_section": combo.grade_section}, "status": "failed", "exams": [],
            "errors": [{"step": step, "exam": None, "error": f"{type(exc).__name__}: {exc}", "url": url}]}
    write_ui_report(Path(out_dir), [], meta)
    return {"combo": asdict(combo), "status": "failed", "values": 0, "errors": 1, "exams": 0, "seconds": 0,
            "dir": out_dir, "log": [f"    ! {step}: {type(exc).__name__}: {exc}"]}


def _worker_main(settings: UiSettings, opts: RunOptions, classes_dir: str, jobs, results, lock, last_login) -> None:
    """One browser for the worker's whole life; takes classes from `jobs` until None."""
    from loam_validator.ui.browser import browser_page

    with browser_page(settings) as page:
        fresh = True
        while True:
            job = jobs.get()
            if job is None:
                break
            combo = Combo(**job)
            out_dir = str(Path(classes_dir) / combo.slug)
            try:
                _ensure_session(page, settings, lock, last_login, fresh)
                fresh = False
            except Exception as exc:
                results.put(_failed_result(combo, out_dir, "login", exc, page.url))
                fresh = True  # try a clean login for the next class
                continue
            lines: list[str] = []
            try:
                r = run_combo(page, combo, opts, Path(out_dir), log=lines.append)
            except Exception as exc:  # run_combo records its own errors; this is a crash
                r = _failed_result(combo, out_dir, "class", exc, page.url)
            r["log"] = lines + r.get("log", [])
            results.put(r)


def is_done(out_dir: Path) -> bool:
    f = out_dir / "ui_values.json"
    if not f.exists():
        return False
    try:
        return json.loads(f.read_text(encoding="utf-8"))["meta"].get("status") in ("done", "partial", "no_exam")
    except Exception:
        return False


def run_classes(settings: UiSettings, combos: list[Combo], opts: RunOptions, run_dir: Path,
                workers: int, log: Log = print) -> list[dict]:
    classes_dir = run_dir / "classes"
    todo = [c for c in combos if not is_done(classes_dir / c.slug)]
    skipped = len(combos) - len(todo)
    if skipped:
        log(f"Resuming: {skipped} class(es) already done, {len(todo)} to go.")
    if not todo:
        return []
    n_workers = max(1, min(workers, len(todo)))
    ctx = mp.get_context("spawn")
    jobs, results = ctx.Queue(), ctx.Queue()
    lock, last_login = ctx.Lock(), ctx.Value("d", 0.0)
    for c in todo:
        jobs.put(asdict(c))
    for _ in range(n_workers):
        jobs.put(None)
    procs = [ctx.Process(target=_worker_main, args=(settings, opts, str(classes_dir), jobs, results, lock,
                                                    last_login), daemon=True) for _ in range(n_workers)]
    for p in procs:
        p.start()

    out: list[dict] = []
    total = len(todo)
    try:
        while len(out) < total:
            try:
                r = results.get(timeout=30)
            except queue.Empty:
                if not any(p.is_alive() for p in procs):
                    log(f"All workers stopped with {total - len(out)} class(es) unfinished — use --resume.")
                    break
                continue
            c = r["combo"]
            mark = {"done": "ok", "partial": "partial", "failed": "FAILED", "no_exam": "no such exam"}[r["status"]]
            log(f"[{len(out) + 1}/{total}] {c['subject']} {c['grade']}-{c['section']}: {mark} — "
                f"{r['exams']} exam(s), {r['values']} values, {r['errors']} error(s), {r['seconds']}s")
            for line in r.get("log", []):
                log(line)
            out.append(r)
    finally:
        for p in procs:
            p.join(timeout=60)
            if p.is_alive():
                p.terminate()
    return out
