"""Match rendered values to expected values by key; compare display strings."""

from __future__ import annotations

from dataclasses import asdict

from loam_validator.models import CHECKS, ComparisonResult, ExpectedValue, ExtractedValue
from loam_validator.normalize.parse import clean, parse_display


def compare(ui: list[ExtractedValue], expected: list[ExpectedValue]) -> list[ComparisonResult]:
    exp_by_key = {e.key: e for e in expected}
    seen: set[str] = set()
    results: list[ComparisonResult] = []

    for v in ui:
        if v.item.startswith("_") or "|_" in v.item or v.source in ("chart_axis", "header"):
            continue  # bookkeeping (row counts, titles) and axis ticks, not data values
        ctx = asdict(v.context)
        e = exp_by_key.get(v.key)
        if e is None:
            results.append(ComparisonResult(v.key, "NO_DB_RULE", v.display_text, None, context=ctx,
                                            note="extracted, but no PostgreSQL rule covers this value"))
            continue
        seen.add(v.key)
        ok = clean(v.display_text) == clean(e.display_text)
        note = "" if ok else f"ui={parse_display(v.display_text)} expected={parse_display(e.display_text)}"
        results.append(ComparisonResult(v.key, "PASS" if ok else "FAIL", v.display_text, e.display_text,
                                        rule=e.rule, note=note, context=ctx, check=e.check))

    for e in expected:
        if e.key not in seen:
            results.append(ComparisonResult(e.key, "MISSING_IN_UI", None, e.display_text, rule=e.rule,
                                            note="expected from DB but not found in the extracted UI values",
                                            check=e.check))
    return results


def summarize(results: list[ComparisonResult]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in results:
        out[r.status] = out.get(r.status, 0) + 1
    return out


def summarize_by_check(results: list[ComparisonResult]) -> dict[str, dict[str, int]]:
    """{check: {PASS: n, FAIL: n, MISSING_IN_UI: n}} in CHECKS order."""
    out: dict[str, dict[str, int]] = {c: {} for c in CHECKS}
    for r in results:
        if not r.check:
            continue
        bucket = out.setdefault(r.check, {})
        bucket[r.status] = bucket.get(r.status, 0) + 1
    return out
