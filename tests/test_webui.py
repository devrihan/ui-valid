"""Run page server: the command it starts and how it reads progress (no browser, no DB)."""

import json

from loam_validator.webui.server import LOG, RUN_STATE, RunManager, run_status


def test_command_uses_exact_sections_or_grades(tmp_path):
    cmd = RunManager.command("Preboard 1 2026-27", [], ["12-A", "10-B"], 2, 5, tmp_path)
    assert cmd[1:5] == ["-m", "loam_validator", "exam", "--exam"]
    assert cmd[cmd.index("--grade-sections") + 1] == "12-A,10-B" and "--grades" not in cmd
    assert cmd[cmd.index("--max-students") + 1] == "5" and "--no-open" in cmd
    cmd = RunManager.command("Preboard 1 2026-27", ["12"], [], 2, 0, tmp_path)
    assert cmd[cmd.index("--grades") + 1] == "12" and "--grade-sections" not in cmd
    cmd = RunManager.command("Preboard 1 2026-27", [], [], 2, 0, tmp_path)
    assert "--grades" not in cmd and "--grade-sections" not in cmd  # every class


def test_progress_from_log(tmp_path):
    (tmp_path / RUN_STATE).write_text(json.dumps({"exam": "Preboard 1 2026-27", "grade_sections": ["12-A"],
                                                  "status": "running"}), encoding="utf-8")
    (tmp_path / LOG).write_text("Discovering…\n", encoding="utf-8")
    s = run_status(tmp_path, tmp_path.parent, live=True)
    assert s["total"] is None and "finding" in s["phase"] and s["report_url"] is None

    (tmp_path / LOG).write_text(
        "3 subject-sections to check for 'Preboard 1 2026-27'. Ones that don't list it are skipped.\n"
        "[1/3] Mathematics 12-A: ok — 1 exam(s), 900 values, 0 error(s), 40s\n"
        "[2/3] Physics 12-A: no such exam — 0 exam(s), 30 values, 0 error(s), 5s\n", encoding="utf-8")
    s = run_status(tmp_path, tmp_path.parent, live=True)
    assert (s["done"], s["total"], s["checked"], s["skipped"]) == (2, 3, 1, 1)
    assert s["scope"] == "12-A"

    # A run that was still "running" when the server stopped is not shown as running.
    assert run_status(tmp_path, tmp_path.parent, live=False)["status"] == "interrupted"

    (tmp_path / RUN_STATE).write_text(json.dumps({"exam": "x", "status": "done"}), encoding="utf-8")
    (tmp_path / "report.html").write_text("<html></html>", encoding="utf-8")
    assert run_status(tmp_path, tmp_path.parent, live=False)["report_url"] == f"/reports/{tmp_path.name}/report.html"
