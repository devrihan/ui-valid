"""Turn rendered UI strings into structured numbers, without changing them.

Comparison is done on the display string (expected values are formatted with
the frontend's own rules), so parsing here is for reporting and diffs only.
"""

from __future__ import annotations

import re
from typing import Any

EMPTY_MARKERS = {"—", "-", "–", ""}

_NUM = r"[+-]?\d+(?:\.\d+)?"
_RATIO = re.compile(rf"^({_NUM})\s*/\s*({_NUM})$")
_PCT = re.compile(rf"^({_NUM})\s*%$")
_MARKS_PCT = re.compile(rf"^({_NUM})\s*\(\s*({_NUM})\s*%\s*\)$")
_PLAIN = re.compile(rf"^{_NUM}$")

# A tooltip line that is the plotted value: "45%", "12", "3/6", "+5%"
VALUE_LINE = re.compile(rf"^(?:{_NUM}%?|{_NUM}\s*/\s*{_NUM})$")


def clean(text: str | None) -> str:
    """Collapse whitespace (incl. NBSP) the way a reader sees the text."""
    if text is None:
        return ""
    return re.sub(r"\s+", " ", text.replace(" ", " ")).strip()


def parse_display(text: str | None) -> dict[str, Any]:
    t = clean(text)
    if t in EMPTY_MARKERS:
        return {"kind": "empty"}
    if m := _MARKS_PCT.match(t):
        return {"kind": "marks_pct", "marks": float(m.group(1)), "pct": float(m.group(2))}
    if m := _RATIO.match(t):
        return {"kind": "ratio", "got": float(m.group(1)), "max": float(m.group(2))}
    if m := _PCT.match(t):
        return {"kind": "percent", "value": float(m.group(1))}
    if _PLAIN.match(t):
        return {"kind": "number", "value": float(t)}
    return {"kind": "text"}


def split_tooltip(lines: list[str]) -> dict[str, str]:
    """Recharts tooltip lines -> label / series / value / description.

    LOAM tooltips are: label, [series label], value, [description...]."""
    lines = [clean(l) for l in lines if clean(l)]
    out = {"label": lines[0] if lines else "", "series": "", "value": "", "description": ""}
    for i, line in enumerate(lines[1:], start=1):
        if VALUE_LINE.match(line):
            out["value"] = line
            out["series"] = " ".join(lines[1:i])
            out["description"] = " ".join(lines[i + 1:])
            break
    else:
        out["description"] = " ".join(lines[1:])
    return out
