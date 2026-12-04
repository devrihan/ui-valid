"""JSON / CSV report writers."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from loam_validator.models import ComparisonResult, ExtractedValue

UI_CSV_COLUMNS = [
    "key", "page", "component", "item", "field", "display_text", "source",
    "subject", "grade", "section", "grade_section", "exam_label", "exam_id", "url", "extra",
]


def write_ui_report(run_dir: Path, values: list[ExtractedValue], meta: dict[str, Any]) -> tuple[Path, Path]:
    run_dir.mkdir(parents=True, exist_ok=True)
    json_path = run_dir / "ui_values.json"
    csv_path = run_dir / "ui_values.csv"
    json_path.write_text(
        json.dumps({"meta": meta, "values": [v.to_dict() for v in values]}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    # utf-8-sig so Excel shows '—' and '–' correctly
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=UI_CSV_COLUMNS)
        w.writeheader()
        for v in values:
            c = v.context
            w.writerow({
                "key": v.key, "page": v.page, "component": v.component, "item": v.item, "field": v.field,
                "display_text": v.display_text, "source": v.source,
                "subject": c.subject, "grade": c.grade, "section": c.section, "grade_section": c.grade_section,
                "exam_label": c.exam_label or "", "exam_id": c.exam_id or "", "url": v.url,
                "extra": json.dumps(v.extra, ensure_ascii=False) if v.extra else "",
            })
    return json_path, csv_path


def load_ui_report(path: Path) -> tuple[dict[str, Any], list[ExtractedValue]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("meta", {}), [ExtractedValue.from_dict(d) for d in data["values"]]


def write_comparison_report(run_dir: Path, results: list[ComparisonResult], meta: dict[str, Any]) -> tuple[Path, Path]:
    run_dir.mkdir(parents=True, exist_ok=True)
    json_path = run_dir / "comparison.json"
    csv_path = run_dir / "comparison.csv"
    json_path.write_text(
        json.dumps({"meta": meta, "results": [asdict(r) for r in results]}, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["check", "key", "status", "ui_text", "expected_text", "rule", "note",
                                          "source", "where", "other_where", "context"])
        w.writeheader()
        for r in results:
            row = asdict(r)
            row["context"] = json.dumps(row["context"], ensure_ascii=False)
            w.writerow(row)
    return json_path, csv_path
