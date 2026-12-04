"""Read values exactly as the frontend rendered them: cards, tables, chart tooltips.

Charts are Recharts SVGs — the numbers exist on screen only inside tooltips,
so each category is hovered (at its x-axis label) and the tooltip text read.
"""

from __future__ import annotations

import re
from typing import Any, Callable
from urllib.parse import parse_qs, unquote_plus, urlparse

from playwright.sync_api import Locator, Page

from loam_validator.errors import ExtractionError
from loam_validator.models import ExtractedValue, FilterContext
from loam_validator.normalize.parse import clean, split_tooltip
from loam_validator.ui import selectors as S
from loam_validator.ui.navigation import ensure_table_view, wait_settled

# An element's text as reading lines: one entry per block that holds text.
# KaTeX renders every formula twice (MathML for screen readers + HTML); the
# MathML copy is skipped so formulas read once.
_WALK_JS = """
(root) => {
  const out = [];
  const inline = new Set(['SPAN','B','STRONG','EM','I','SUB','SUP','A','CODE']);
  const walk = (n) => {
    if (n.classList && n.classList.contains('katex-mathml')) return;
    const style = getComputedStyle(n);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const kids = Array.from(n.children);
    const ownText = Array.from(n.childNodes).some((c) => c.nodeType === 3 && c.textContent.trim());
    if (kids.length === 0 || (ownText && kids.every((k) => inline.has(k.tagName)))) {
      const clone = n.cloneNode(true);
      clone.querySelectorAll('.katex-mathml').forEach((m) => m.remove());
      const t = (clone.textContent || '').replace(/\\s+/g, ' ').trim();
      if (t) out.push(t);
      return;
    }
    kids.forEach(walk);
  };
  walk(root);
  return out;
}
"""

_TABLE_JS = """
(table) => {
  const lines = """ + _WALK_JS + """;
  const txt = (n) => (n.textContent || '').replace(/\\s+/g, ' ').trim();
  const headers = Array.from(table.querySelectorAll('thead th')).map(txt);
  const rows = Array.from(table.querySelectorAll('tbody tr')).map((tr) => ({
    cells: Array.from(tr.querySelectorAll(':scope > td')).map((td) => lines(td)),
    links: Array.from(tr.querySelectorAll('a[href]')).map((a) => a.getAttribute('href')),
  }));
  // Title: the nearest heading that precedes the table inside an ancestor.
  let title = '';
  const sel = 'h1,h2,h3,h4,[data-slot="card-title"],p[class*="font-semibold"]';
  let anc = table.parentElement;
  for (let depth = 0; anc && depth < 10 && !title; depth++, anc = anc.parentElement) {
    const cands = Array.from(anc.querySelectorAll(sel)).filter(
      (c) => !table.contains(c) && c.offsetParent !== null &&
             (c.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING));
    if (cands.length) title = txt(cands[cands.length - 1]);
  }
  return { title, headers, rows };
}
"""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "untitled"


def text_lines(locator: Locator) -> list[str]:
    return locator.evaluate(_WALK_JS)


def cell_text(lines: list[str]) -> str:
    """A table cell holding several blocks ('Inverse Trig…' + '6 Students')."""
    return " | ".join(lines)


class Collector:
    """Accumulates ExtractedValues for one page/context."""

    def __init__(self, page: Page, page_name: str, ctx: FilterContext):
        self.page = page
        self.page_name = page_name
        self.ctx = ctx
        self.values: list[ExtractedValue] = []

    def add(self, component: str, item: str, field: str, text: str, source: str, **extra: Any) -> None:
        self.values.append(
            ExtractedValue(
                page=self.page_name,
                component=component,
                item=clean(item),
                field=field,
                display_text=clean(text),
                source=source,
                url=self.page.url,
                context=self.ctx,
                extra={k: v for k, v in extra.items() if v not in (None, "", [], {})},
            )
        )


# ── charts ──────────────────────────────────────────────────────────────────


def _tooltip_lines(chart: Locator) -> list[str]:
    """Lines of the chart's tooltip if it is showing, else []. One evaluate on
    the chart itself, so a tooltip that unmounts can't leave a locator waiting."""
    return chart.evaluate(
        f"""(w) => {{
            const t = w.querySelector('{S.CHART_TOOLTIP}');
            if (!t || getComputedStyle(t).visibility === 'hidden') return [];
            return ({_WALK_JS})(t);
        }}"""
    )


def extract_chart(col: Collector, scope: Locator, component: str, item_prefix: str = "") -> int:
    """Hover every x-axis category of the visible chart in `scope`; record tooltips."""
    page = col.page
    chart = scope.locator(S.VISIBLE_PANEL_CHART).first
    if chart.count() == 0:
        col.add(component, f"{item_prefix}_chart", "rendered", "no chart", "chart_axis")
        return 0
    chart.scroll_into_view_if_needed()
    ticks = chart.locator(S.CHART_X_TICK)
    if ticks.count() == 0:
        ticks = chart.locator(S.CHART_X_TICK_LEGACY)
    n = ticks.count()
    col.add(component, f"{item_prefix}_chart", "category_count", str(n), "chart_axis")

    page.mouse.move(0, 0)
    previous: list[str] = []
    previous_label = None
    seen: dict[str, int] = {}
    for i in range(n):
        tick = ticks.nth(i)
        tick.scroll_into_view_if_needed()
        axis_label = clean(tick.text_content())
        tb = tick.bounding_box()
        grid = chart.locator(S.CHART_GRID).first
        gb = grid.bounding_box() if grid.count() else chart.bounding_box()
        if not tb or not gb:
            col.add(component, item_prefix + (axis_label or f"#{i + 1}"), "tooltip_error", "category not on screen",
                    "chart_tooltip")
            continue
        page.mouse.move(tb["x"] + tb["width"] / 2, gb["y"] + gb["height"] * 0.6)

        # A category whose label repeats the previous one (the exam By Question
        # chart draws some questions twice) can show an identical tooltip, so
        # wait less for a change that may never come.
        same_label = axis_label == previous_label
        lines: list[str] = []
        for _ in range(8 if same_label else 30):  # ~0.8 s / ~3 s for the tooltip to move
            lines = _tooltip_lines(chart)
            if lines and lines != previous:
                break
            page.wait_for_timeout(100)
        previous_label = axis_label
        if not lines or (lines == previous and not same_label):
            col.add(component, item_prefix + (axis_label or f"#{i + 1}"), "tooltip_error", "tooltip did not appear",
                    "chart_tooltip", axis_label=axis_label, index=i)
            continue
        previous = lines

        parts = split_tooltip(lines)
        item = parts["label"] or axis_label
        seen[item] = seen.get(item, 0) + 1
        duplicate = seen[item] > 1
        if duplicate:
            item = f"{item} (#{seen[item]})"
        item = item_prefix + item
        meta = {"axis_label": axis_label, "index": i, "tooltip_lines": lines, "duplicate_label": duplicate or None}
        col.add(component, item, "axis_label", axis_label, "chart_axis", index=i)
        if parts["series"]:
            col.add(component, item, "tooltip_series", parts["series"], "chart_tooltip", **meta)
        col.add(component, item, "tooltip_value", parts["value"], "chart_tooltip", **meta)
        if parts["description"]:
            col.add(component, item, "tooltip_text", parts["description"], "chart_tooltip", **meta)
    page.mouse.move(0, 0)
    dupes = sorted(k for k, c in seen.items() if c > 1)
    if dupes:
        col.add(component, f"{item_prefix}_chart", "duplicate_labels", ", ".join(dupes), "chart_axis")
    return n


# ── tables ──────────────────────────────────────────────────────────────────


def _read_table(table: Locator) -> dict[str, Any]:
    return table.evaluate(_TABLE_JS)


def _next_page_button(table: Locator) -> Locator | None:
    container = table.locator("xpath=ancestor::*[.//button[@aria-label='Next page']][1]")
    if container.count() == 0:
        return None
    btn = container.first.locator(S.TABLE_NEXT_PAGE).first
    return btn if btn.count() else None


def _wait_rows_change(col: Collector, table: Locator, before: list) -> dict[str, Any]:
    """After a page click: wait for new rows, then for them to hold still."""
    last = None
    for _ in range(50):  # ~5 s
        cur = _read_table(table)
        if cur["rows"] != before and last is not None and cur["rows"] == last["rows"]:
            return cur
        last = cur
        col.page.wait_for_timeout(100)
    return last  # type: ignore[return-value]


def _exam_id_from_links(links: list[str]) -> str | None:
    for href in links:
        m = re.search(r"[?&]exam=([^&]+)", href or "")
        if m:
            return unquote_plus(m.group(1))
    return None


def _emit_rows(col: Collector, component: str, title: str, headers: list[str],
               pages: list[list[dict[str, Any]]], **extra: Any) -> int:
    item_col = 1 if headers and headers[0] in ("#", "") and len(headers) > 1 else 0
    seen: dict[str, int] = {}
    signatures: set[str] = set()
    repeated = 0
    row_count = 0
    for page_no, rows in enumerate(pages, start=1):
        for row in rows:
            cells = row["cells"]
            if not cells or (len(cells) == 1 and len(headers) > 1):
                continue  # empty-state or group-header row
            # A row identical to one already read (all cells) is a stale row
            # left on screen by the previous page — LOAM's Analysis tables keep
            # them when two rows share a React key. Count it, don't re-read it.
            signature = repr(cells)
            if signature in signatures:
                repeated += 1
                continue
            signatures.add(signature)
            row_count += 1
            item_lines = cells[item_col] if item_col < len(cells) else []
            item = item_lines[0] if item_lines else f"row{row_count}"
            seen[item] = seen.get(item, 0) + 1
            if seen[item] > 1:
                item = f"{item} (#{seen[item]})"
            exam_id = _exam_id_from_links(row["links"])
            for ci, lines in enumerate(cells):
                header = headers[ci] if ci < len(headers) else f"col{ci}"
                if not header:
                    continue
                if ci == item_col:
                    if len(lines) > 1:  # e.g. chapter name + "6 Students"
                        col.add(component, item, f"{header} (detail)", cell_text(lines[1:]), "table_cell",
                                table_title=title)
                    continue
                col.add(component, item, header, cell_text(lines), "table_cell",
                        table_title=title, page_no=page_no, exam_id=exam_id, links=row["links"], **extra)
    col.add(component, "_table", "row_count", str(row_count), "table_cell", table_title=title, pages=len(pages))
    if repeated:
        col.add(component, "_table", "stale_rows",
                f"{repeated} rows from earlier pages stayed on screen after paging", "table_cell", table_title=title)
    dupes = sorted(k for k, c in seen.items() if c > 1)
    if dupes:
        col.add(component, "_table", "duplicate_rows", ", ".join(dupes), "table_cell", table_title=title)
    return row_count


def extract_table(col: Collector, table: Locator, component: str | None = None, max_pages: int = 100) -> str:
    first = _read_table(table)
    title = first["title"] or "untitled"
    component = component or f"table:{_slug(title)}"
    headers = [clean(h) for h in first["headers"]]

    pages = [first["rows"]]
    btn = _next_page_button(table)
    while btn is not None and btn.is_enabled() and len(pages) < max_pages:
        btn.click()
        cur = _wait_rows_change(col, table, pages[-1])
        if cur["rows"] in pages:
            # Next didn't move to new rows: stop rather than re-read pages.
            col.add(component, "_table", "pagination_warning",
                    f"page {len(pages) + 1} repeated an earlier page; stopped", "table_cell", table_title=title)
            break
        pages.append(cur["rows"])
        btn = _next_page_button(table)

    _emit_rows(col, component, title, headers, pages)
    return component


def extract_visible_tables(col: Collector, scope: Locator | None = None, prefix: str = "") -> list[str]:
    root = scope or col.page.locator("body")
    tables = root.locator("table").filter(visible=True)
    names = []
    for i in range(tables.count()):
        t = tables.nth(i)
        title = _read_table(t)["title"] or f"untitled_{i}"
        names.append(extract_table(col, t, component=f"{prefix}table:{_slug(title)}"))
    return names


def _first_visible_table(page: Page) -> Locator:
    table = page.locator("table").filter(visible=True).first
    if table.count() == 0:
        raise ExtractionError(f"No table rendered on {page.url}.")
    return table


# ── pages ───────────────────────────────────────────────────────────────────


def extract_dashboard(page: Page, ctx: FilterContext) -> list[ExtractedValue]:
    """Teacher Exams dashboard (app/(dashboard)/dashboard/page.tsx)."""
    col = Collector(page, "dashboard", ctx)
    chart_card = page.locator('[data-slot="card"]').filter(
        has=page.get_by_role("tab", name=S.DASHBOARD_CHART_TABS["by_exam"], exact=True)
    ).first
    if chart_card.count() == 0:
        raise ExtractionError("Dashboard chart card (By Exam / By Chapter / By Student) not found.")
    for key, label in S.DASHBOARD_CHART_TABS.items():
        chart_card.get_by_role("tab", name=label, exact=True).click()
        page.wait_for_timeout(450)  # SlidePanels 300 ms transform
        wait_settled(page)
        title = clean(chart_card.locator('[data-slot="card-title"]').first.text_content())
        col.add(f"chart:{key}", "_chart", "title", title, "header")
        extract_chart(col, chart_card, f"chart:{key}")

    ensure_table_view(page)
    table = page.locator('table[data-slot="table"]').filter(visible=True).first
    if table.count() == 0:
        col.add("assessment_table", "_table", "row_count", "0", "table_cell", note="no assessment table rendered")
    else:
        extract_table(col, table, component="assessment_table")

    # Grid view renders the same exams as StatCards; read those too.
    grid = page.locator('[role="tab"][aria-label="Grid view"]')
    if grid.count():
        grid.first.click()
        wait_settled(page)
        cards = page.locator('a[href*="/exam/"] [data-slot="card"]').filter(visible=True)
        for i in range(cards.count()):
            lines = text_lines(cards.nth(i))
            # StatCard: name, subtitle, label ('Class average'), value
            if len(lines) >= 4:
                col.add("assessment_cards", lines[0], "subtitle", lines[1], "card")
                col.add("assessment_cards", lines[0], lines[2], lines[3], "card")
        ensure_table_view(page)
    return col.values


def extract_exam_page(page: Page, ctx: FilterContext, include_analysis: bool = True) -> list[ExtractedValue]:
    """Exam detail (app/(dashboard)/exam/[examId]/page.tsx): Summary + Analysis tabs."""
    col = Collector(page, "exam", ctx)
    # The layout also renders a hidden mobile placeholder <h1>; read the visible one.
    h1 = page.locator("h1").filter(visible=True).first
    col.add("header", "exam", "title", h1.text_content() or "", "header")
    subtitle = page.locator("h1 + p").filter(visible=True).first
    if subtitle.count():
        col.add("header", "exam", "subtitle", subtitle.text_content() or "", "header")

    summary_tab = page.get_by_role("tab", name=S.EXAM_TAB_SUMMARY, exact=True)
    if summary_tab.get_attribute("data-state") != "active":
        summary_tab.click()
        wait_settled(page)
    card = page.locator("div.rounded-xl").filter(
        has=page.get_by_text(S.SECTION_AVERAGE_LABEL, exact=True)
    ).last
    if card.count() == 0:
        raise ExtractionError("Section average card not found on the exam page.")
    lines = text_lines(card)
    # [label, value, (trend value, trend label)]
    col.add("card:section_average", S.SECTION_AVERAGE_LABEL, "value", lines[1] if len(lines) > 1 else "", "card",
            lines=lines)
    col.add("card:section_average", S.SECTION_AVERAGE_LABEL, "trend_value", lines[2] if len(lines) > 2 else "", "card")
    col.add("card:section_average", S.SECTION_AVERAGE_LABEL, "trend_label", lines[3] if len(lines) > 3 else "", "card")
    extract_visible_tables(col, prefix="summary:")

    if include_analysis:
        page.get_by_role("tab", name=S.EXAM_TAB_ANALYSIS, exact=True).click()
        wait_settled(page)
        first_btn = page.get_by_role("button", name=S.ANALYSIS_CHART_TABS["by_question"], exact=True)
        if first_btn.count() == 0:
            raise ExtractionError("Analysis tab opened but its chart tabs (By Question/…) are missing.")
        chart_box = page.locator("div.rounded-lg").filter(has=first_btn).filter(
            has=page.locator(".recharts-wrapper")
        ).last
        for key, label in S.ANALYSIS_CHART_TABS.items():
            btn = page.get_by_role("button", name=label, exact=True)
            if btn.count() == 0:
                continue  # 'By Student' is absent in the personal (student) view
            btn.first.click()
            page.wait_for_timeout(450)
            wait_settled(page)
            col.add(f"analysis:chart:{key}", "_chart", "title",
                    clean(chart_box.locator("p").first.text_content()), "header")
            extract_chart(col, chart_box, f"analysis:chart:{key}")
            extract_visible_tables(col, prefix=f"analysis:{key}:")
    return col.values


def extract_questions_page(page: Page, ctx: FilterContext) -> list[ExtractedValue]:
    """/question (app/(dashboard)/question/page.tsx): one collapsible group per
    exam of the year; reads the selected exam's group only."""
    col = Collector(page, "questions", ctx)
    table = _first_visible_table(page)
    group = clean(ctx.exam_label)

    def segment(data: dict[str, Any]) -> tuple[int | None, list[dict[str, Any]], list[str]]:
        rows, start, groups = data["rows"], None, []
        for i, r in enumerate(rows):
            if len(r["cells"]) == 1:  # group header row (colSpan)
                name = clean(cell_text(r["cells"][0]))
                groups.append(name)
                if name == group:
                    start = i
        if start is None:
            return None, [], groups
        body = []
        for r in rows[start + 1:]:
            if len(r["cells"]) == 1:
                break
            body.append(r)
        return start, body, groups

    data = _read_table(table)
    start, body, groups = segment(data)
    if start is None:
        raise ExtractionError(f"/question has no group for exam '{group}'. Groups shown: {groups}")
    if not body:  # collapsed: open it with the real header-row click
        table.locator("tbody tr").nth(start).click()
        for _ in range(30):
            page.wait_for_timeout(100)
            start, body, _ = segment(_read_table(table))
            if body:
                break
    headers = [clean(h) for h in data["headers"]]
    _emit_rows(col, "question_page", group, headers, [body])
    return col.values


def extract_chapters_page(page: Page, ctx: FilterContext) -> list[ExtractedValue]:
    """/chapter (app/(dashboard)/chapter/page.tsx), table view."""
    col = Collector(page, "chapters", ctx)
    # The page opens in table view (useState('table')).
    extract_table(col, _first_visible_table(page), component="chapter_page")
    return col.values


def extract_students_page(page: Page, ctx: FilterContext) -> list[ExtractedValue]:
    """/student (app/(dashboard)/student/page.tsx): roster with Score/Strongest/Weakest."""
    col = Collector(page, "students", ctx)
    extract_table(col, _first_visible_table(page), component="student_page")
    return col.values


def extract_student_details(page: Page, ctx: FilterContext, max_students: int,
                            back_to_list: Callable[[], None]) -> list[ExtractedValue]:
    """Open each student from /student and read the detail page's By Chapter chart
    (per-student chapter marks: got/chapterMax)."""
    col = Collector(page, "student_detail", ctx)
    rows = _read_table(_first_visible_table(page))["rows"]
    rolls = [r["cells"][0][0] for r in rows if r["cells"] and r["cells"][0]]
    if max_students > 0:
        rolls = rolls[:max_students]
    by_slug = {r.lower(): r for r in rolls}  # detail URLs carry the roll lowercased
    done: set[str] = set()

    def read_current() -> str | None:
        slug = unquote_plus(urlparse(page.url).path.rstrip("/").split("/")[-1])
        roll = by_slug.get(slug)
        if roll is None or roll in done:
            return None
        admission = (parse_qs(urlparse(page.url).query).get("admission") or [""])[0]
        btn = page.get_by_role("button", name="By Chapter", exact=True).first
        if btn.count() == 0:
            col.add("chart:by_chapter", f"{roll}|_chart", "rendered", "no By Chapter tab", "chart_axis",
                    admission=admission)
        else:
            btn.click()
            page.wait_for_timeout(450)
            wait_settled(page)
            box = page.locator("div").filter(has=btn).filter(has=page.locator(".recharts-wrapper")).last
            before = len(col.values)
            extract_chart(col, box, "chart:by_chapter", item_prefix=f"{roll}|")
            for v in col.values[before:]:
                v.extra.update({"roll": roll, "admission": admission})
        done.add(roll)
        return roll

    def open_from_list(roll: str) -> bool:
        table = _first_visible_table(page)
        current = [r["cells"][0][0] if r["cells"] and r["cells"][0] else "" for r in _read_table(table)["rows"]]
        if roll not in current:
            col.add("chart:by_chapter", f"{roll}|_chart", "error", "row not found on /student", "chart_axis")
            return False
        table.locator("tbody tr").nth(current.index(roll)).get_by_role("button", name="View").first.click()
        page.wait_for_url(re.compile(r"/student/[^/?]+"), wait_until="commit")
        wait_settled(page)
        return True

    # Walk the roster with the detail page's own "Next student" button: one
    # client-side navigation per student instead of a list reload each time.
    if rolls and open_from_list(rolls[0]):
        while True:
            if unquote_plus(urlparse(page.url).path.rstrip("/").split("/")[-1]) not in by_slug:
                break  # walked past the students asked for (--max-students)
            read_current()
            if len(done) >= len(rolls):
                break
            nxt = page.locator('button[aria-label^="Next student"]').first
            if nxt.count() == 0 or not nxt.is_enabled():
                break
            old = page.url
            nxt.click()
            page.wait_for_url(lambda u: u != old, wait_until="commit")
            page.wait_for_timeout(300)  # let the page drop the previous student's chart
            wait_settled(page)
            slug = unquote_plus(urlparse(page.url).path.rstrip("/").split("/")[-1])
            if by_slug.get(slug) in done:
                break  # wrapped around
        back_to_list()

    # Anyone "Next" skipped (rosters can order differently): open from the list.
    for roll in rolls:
        if roll in done:
            continue
        if open_from_list(roll):
            read_current()
            back_to_list()
    return col.values
