"""Local run page: pick an exam, classes and sections, press Run, get the report.

    python -m loam_validator ui          (from Git Bash on prod: ./run_prod.sh ui)

Serves http://127.0.0.1:<port>/ only (never other machines). One run at a time:
runs share one dashboard login, and Keycloak rejects parallel logins of a user.
Each run is the `exam` command in a child process; its output goes to
<run folder>/run.log, which this server reads for progress.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from loam_validator.config import PROJECT_ROOT, DbSettings, UiSettings
from loam_validator.normalize.loam_format import format_exam_name

HERE = Path(__file__).parent
PAGE = HERE / "page.html"
STYLE = HERE.parent / "report" / "style.css"
RUN_STATE = "ui_run.json"  # per run folder: what the UI asked for, and how it ended
LOG = "run.log"

GRADE_SECTION = re.compile(r"^[0-9A-Za-z]{1,4}-[0-9A-Za-z]{1,6}$")


def _num_key(s: str):
    return (0, int(s), "") if s.isdigit() else (1, 0, s)


# ── dropdown options ────────────────────────────────────────────────────────


def load_options() -> dict:
    """{exams: [{label, grades: {grade: [sections]}}]} from PostgreSQL.

    Labels are the dashboard's display names ('Preboard 1 2026-27'); several
    backend exam ids (one per grade / subject paper) share one label."""
    from loam_validator.db.adapter import PostgresAdapter

    with PostgresAdapter(DbSettings.from_env()) as db:
        rows = db.exam_sections()
    exams: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in rows:
        exams[format_exam_name(r["exam"])][str(r["grade"])].add(str(r["section"]))
    out = []
    for label, grades in exams.items():
        out.append({"label": label, "grades": {g: sorted(s, key=_num_key)
                                               for g, s in sorted(grades.items(), key=lambda kv: _num_key(kv[0]))}})
    # Exams with a year first, newest year first, then by name.
    def order(e):
        m = re.search(r"(\d{4})-\d{2}$", e["label"])
        return (0 if m else 1, -(int(m.group(1)) if m else 0), e["label"].casefold())
    return {"exams": sorted(out, key=order)}


# ── runs ────────────────────────────────────────────────────────────────────


class RunManager:
    def __init__(self, report_dir: Path):
        self.report_dir = report_dir
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.run_dir: Path | None = None

    def active(self) -> Path | None:
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return self.run_dir
            return None

    def start(self, exam: str, grades: list[str], grade_sections: list[str], workers: int,
              max_students: int) -> Path:
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                raise RuntimeError("A run is already in progress. Wait for it or cancel it first.")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", f"exam-{exam}").strip("_")
            run_dir = self.report_dir / f"{stamp}_{safe}"
            run_dir.mkdir(parents=True, exist_ok=True)
            cmd = self.command(exam, grades, grade_sections, workers, max_students, run_dir)
            state = {"exam": exam, "grades": grades, "grade_sections": grade_sections, "workers": workers,
                     "max_students": max_students, "started_at": datetime.now().isoformat(timespec="seconds"),
                     "status": "running"}
            (run_dir / RUN_STATE).write_text(json.dumps(state, indent=2), encoding="utf-8")
            log = (run_dir / LOG).open("w", encoding="utf-8")
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            env = os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
            self.proc = subprocess.Popen(cmd, cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, env=env, creationflags=flags,
                                         start_new_session=os.name != "nt")
            self.run_dir = run_dir
            threading.Thread(target=self._wait, args=(self.proc, run_dir, log), daemon=True).start()
            return run_dir

    @staticmethod
    def command(exam: str, grades: list[str], grade_sections: list[str], workers: int, max_students: int,
                run_dir: Path) -> list[str]:
        """The `exam` run as a child process (argument list: no shell, nothing to escape)."""
        cmd = [sys.executable, "-m", "loam_validator", "exam", "--exam", exam, "--out", str(run_dir),
               "--workers", str(workers), "--max-students", str(max_students), "--no-open"]
        if grade_sections:
            cmd += ["--grade-sections", ",".join(grade_sections)]
        elif grades:
            cmd += ["--grades", ",".join(grades)]
        return cmd

    def _wait(self, proc: subprocess.Popen, run_dir: Path, log) -> None:
        code = proc.wait()
        log.close()
        state = _read_state(run_dir)
        if state.get("status") == "running":
            state["status"] = "done" if code == 0 and (run_dir / "report.html").exists() else "failed"
        state["exit_code"] = code
        state["finished_at"] = datetime.now().isoformat(timespec="seconds")
        (run_dir / RUN_STATE).write_text(json.dumps(state, indent=2), encoding="utf-8")

    def cancel(self) -> bool:
        with self.lock:
            proc, run_dir = self.proc, self.run_dir
            if proc is None or proc.poll() is not None:
                return False
            state = _read_state(run_dir)
            state["status"] = "cancelled"
            (run_dir / RUN_STATE).write_text(json.dumps(state, indent=2), encoding="utf-8")
            if os.name == "nt":  # the run starts browser worker processes: end the whole tree
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
            return True


def _read_state(run_dir: Path) -> dict:
    try:
        return json.loads((run_dir / RUN_STATE).read_text(encoding="utf-8"))
    except Exception:
        return {}


_DONE_LINE = re.compile(r"^\[(\d+)/(\d+)\] (.+?): (ok|partial|FAILED|no such exam)\b")


def run_status(run_dir: Path, report_dir: Path, live: bool) -> dict:
    """Progress for the page, read from the run's files."""
    state = _read_state(run_dir)
    try:
        lines = (run_dir / LOG).read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        lines = []
    total, done, checked, skipped, failed, planned = None, 0, 0, 0, 0, None
    for ln in lines:
        m = re.match(r"^(\d+) subject-sections to check", ln)
        if m:
            planned = int(m.group(1))
        m = re.match(r"^Resuming: (\d+) class\(es\) already done, (\d+) to go", ln)
        if m:
            planned = int(m.group(2))
        m = _DONE_LINE.match(ln)
        if m:
            done, total = int(m.group(1)), int(m.group(2))
            kind = m.group(4)
            skipped += kind == "no such exam"
            failed += kind == "FAILED"
            checked += kind in ("ok", "partial")
    total = total or planned
    status = state.get("status", "unknown")
    if status == "running" and not live:
        status = "interrupted"  # the server restarted while this run was going
    phase = ("Logging in and finding class-sections on the dashboard…" if total is None
             else f"Checking class-sections: {done} of {total} finished")
    if status != "running":
        phase = {"done": "Finished", "failed": "Run failed", "cancelled": "Cancelled",
                 "interrupted": "Stopped (server restarted)"}.get(status, status)
    report = run_dir / "report.html"
    return {
        "id": run_dir.name,
        "exam": state.get("exam"),
        "scope": _scope_text(state),
        "status": status,
        "phase": phase,
        "done": done, "total": total, "checked": checked, "skipped": skipped, "failed": failed,
        "started_at": state.get("started_at"), "finished_at": state.get("finished_at"),
        "report_url": f"/reports/{run_dir.name}/report.html" if report.exists() and status != "running" else None,
        "log_tail": lines[-14:],
        "folder": str(run_dir),
    }


def _scope_text(state: dict) -> str:
    if state.get("grade_sections"):
        return ", ".join(state["grade_sections"])
    if state.get("grades"):
        return "Class " + ", ".join(state["grades"]) + " · all sections"
    return "All classes · all sections"


def recent_runs(report_dir: Path, active: Path | None, limit: int = 15) -> list[dict]:
    if not report_dir.exists():
        return []
    dirs = sorted((d for d in report_dir.iterdir() if (d / RUN_STATE).exists()), key=lambda d: d.name, reverse=True)
    return [run_status(d, report_dir, live=d == active) for d in dirs[:limit]]


# ── HTTP ────────────────────────────────────────────────────────────────────


def make_handler(manager: RunManager, report_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "loam-validator-ui"

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            if path in ("/", "/index.html"):
                html = PAGE.read_text(encoding="utf-8").replace("/*__CSS__*/", STYLE.read_text(encoding="utf-8"))
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/options":
                try:
                    return self._json(load_options())
                except Exception as exc:
                    return self._json({"error": _db_error_text(exc)}, 503)
            if path == "/api/state":
                active = manager.active()
                return self._json({
                    "active": run_status(active, report_dir, live=True) if active else None,
                    "runs": recent_runs(report_dir, active),
                })
            if path.startswith("/reports/"):
                return self._report_file(path[len("/reports/"):])
            self._send(404, b"Not found", "text/plain")

        def _report_file(self, rel: str) -> None:
            target = (report_dir / rel).resolve()
            if not target.is_relative_to(report_dir.resolve()) or not target.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = {".html": "text/html; charset=utf-8", ".png": "image/png", ".json": "application/json",
                     ".csv": "text/csv; charset=utf-8"}.get(target.suffix.lower(), "application/octet-stream")
            self._send(200, target.read_bytes(), ctype)

        def do_POST(self):
            # Same-origin only: a page on another site can't start or cancel runs.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self._json({"error": "Cross-origin request refused."}, 403)
            path = urlparse(self.path).path
            if path == "/api/cancel":
                return self._json({"cancelled": manager.cancel()})
            if path != "/api/run":
                return self._send(404, b"Not found", "text/plain")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                exam = str(body.get("exam") or "").strip()
                grades = [str(g) for g in body.get("grades") or []]
                grade_sections = [str(s) for s in body.get("grade_sections") or []]
                workers = max(1, min(4, int(body.get("workers") or 2)))
                max_students = max(0, int(body.get("max_students") or 0))
            except (ValueError, TypeError):
                return self._json({"error": "Bad request."}, 400)
            if not exam or len(exam) > 120:
                return self._json({"error": "Pick an exam."}, 400)
            if any(not g.isalnum() or len(g) > 4 for g in grades) or \
                    any(not GRADE_SECTION.match(s) for s in grade_sections):
                return self._json({"error": "Bad class or section."}, 400)
            try:
                run_dir = manager.start(exam, grades, grade_sections, workers, max_students)
            except RuntimeError as exc:
                return self._json({"error": str(exc)}, 409)
            self._json(run_status(run_dir, report_dir, live=True), 202)

    return Handler


def _db_error_text(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {exc}"
    if "Connection refused" in text or "connection failed" in text.lower() or "timeout" in text.lower():
        return "Can't reach the prod database. Is the SSH tunnel open (prod_tunnel)? " + text
    if "password" in text.lower() or "not configured" in text.lower():
        return "Database login missing. Start this page with ./run_prod.sh ui so the password is set. " + text
    return text


def serve(port: int = 8765, open_browser: bool = True, manager: RunManager | None = None) -> None:
    report_dir = manager.report_dir if manager else UiSettings.from_env().report_dir
    report_dir.mkdir(parents=True, exist_ok=True)
    manager = manager or RunManager(report_dir)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(manager, report_dir))
    url = f"http://127.0.0.1:{port}/"
    print(f"LOAM validator run page: {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if manager.active():
            print("Stopping the run in progress…")
            manager.cancel()
            time.sleep(1)
        httpd.server_close()
