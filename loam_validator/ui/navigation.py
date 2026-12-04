"""Drive the real UI: sidebar -> Exams dashboard -> filters -> exam detail."""

from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PwTimeout

from loam_validator.errors import NavigationError
from loam_validator.models import FilterContext
from loam_validator.normalize.loam_format import format_exam_name
from loam_validator.normalize.parse import clean
from loam_validator.ui import selectors as S


def wait_settled(page: Page, timeout_ms: int = 30000) -> None:
    """Wait until LOAM's loading placeholders are gone.

    LOAM renders Skeletons / 'Loading…' while fetches are in flight
    (beaver#786), so their absence is the signal that numbers are final."""
    try:
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except PwTimeout:
        pass
    try:
        page.wait_for_function(
            """() => {
                const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
                const sk = [...document.querySelectorAll('[data-slot="skeleton"]')].some(visible);
                const loading = [...document.querySelectorAll('main [role="status"], main p, main div')]
                    .some((el) => visible(el) && el.childElementCount === 0 &&
                         /^Loading(…|\\.\\.\\.)$|^Loading section analysis…$/.test((el.textContent || '').trim()));
                return !sk && !loading;
            }""",
            timeout=timeout_ms,
        )
    except PwTimeout as exc:
        raise NavigationError(f"Page never finished loading (skeleton/'Loading…' still visible) at {page.url}") from exc
    page.wait_for_timeout(300)  # let recharts finish its entry animation


def wait_hydrated(page: Page, selector: str) -> None:
    """Wait until React has attached to `selector`. Server-rendered markup is
    clickable before hydration, but clicks then do nothing (or the wrong thing)."""
    try:
        page.wait_for_function(
            """(sel) => [...document.querySelectorAll(sel)].some(
                   (el) => Object.keys(el).some((k) => k.startsWith('__reactProps')))""",
            arg=selector,
        )
    except PwTimeout as exc:
        raise NavigationError(f"Page at {page.url} never hydrated ({selector}).") from exc


def click_sidebar(page: Page, href: str) -> None:
    """Navigate with the real sidebar link to `href` (e.g. '/question')."""
    if urlparse(page.url).path == href:
        return
    selector = f'a[href="{href}"]'
    wait_hydrated(page, selector)
    link = page.locator(selector).filter(visible=True).first
    try:
        link.click()
        page.wait_for_url(re.compile(re.escape(href) + r"(\?|$)"), wait_until="commit")
    except PwTimeout as exc:
        raise NavigationError(f"Could not reach {href} via its sidebar link.") from exc


def open_exams_dashboard(page: Page) -> None:
    click_sidebar(page, S.DASHBOARD_PATH)

    try:
        page.get_by_role("heading", name=S.DASHBOARD_HEADING, exact=True).wait_for()
        page.get_by_role("heading", name=S.DASHBOARD_EXAM_PICKER_HEADING).wait_for()
    except PwTimeout as exc:
        raise NavigationError(
            "Reached /dashboard but the teacher Exams view did not render "
            "(a student account shows a different dashboard; this validator targets the teacher view)."
        ) from exc


def _filter_trigger(page: Page, prefix: str) -> Locator:
    trigger = page.locator(S.FILTER_TRIGGER).filter(has_text=prefix).first
    try:
        trigger.wait_for(state="visible")
    except PwTimeout as exc:
        raise NavigationError(f"Filter '{prefix}' not found on {page.url}.") from exc
    return trigger


def _trigger_value(trigger: Locator, prefix: str) -> str:
    return clean(trigger.inner_text()).removeprefix(prefix).strip()


def select_filter(page: Page, prefix: str, option: str) -> None:
    trigger = _filter_trigger(page, prefix)
    if _trigger_value(trigger, prefix) == option:
        return
    trigger.click()
    listbox = page.locator(S.SELECT_LISTBOX).filter(visible=True).first
    try:
        listbox.wait_for(state="visible")
    except PwTimeout as exc:
        raise NavigationError(f"Filter '{prefix}' did not open its option list.") from exc
    target = listbox.get_by_role("option", name=option, exact=True)
    if target.count() == 0:
        available = [clean(t) for t in listbox.locator(S.SELECT_OPTION).all_inner_texts()]
        page.keyboard.press("Escape")
        raise NavigationError(f"'{option}' is not offered by filter '{prefix}'. Options shown: {available}")
    target.first.click()

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if _trigger_value(trigger, prefix) == option:
            return
        page.wait_for_timeout(150)
    raise NavigationError(f"Picked '{option}' in '{prefix}' but the trigger shows '{_trigger_value(trigger, prefix)}'.")


def list_filter_options(page: Page, prefix: str) -> list[str]:
    """Open a filter, read every option it offers, close it again."""
    trigger = _filter_trigger(page, prefix)
    trigger.click()
    listbox = page.locator(S.SELECT_LISTBOX).filter(visible=True).first
    try:
        listbox.wait_for(state="visible")
    except PwTimeout as exc:
        raise NavigationError(f"Filter '{prefix}' did not open its option list.") from exc
    options = [clean(t) for t in listbox.locator(S.SELECT_OPTION).all_inner_texts()]
    page.keyboard.press("Escape")
    listbox.wait_for(state="hidden")
    return options


def apply_dashboard_filters(page: Page, subject: str, grade_section: str) -> None:
    # Subject first: page-filters.tsx may jump the grade to one that carries
    # the subject, and the Grade-Sec list is scoped to the chosen subject.
    select_filter(page, S.FILTER_SUBJECT, subject)
    wait_settled(page)
    select_filter(page, S.FILTER_GRADE_SECTION, grade_section)
    wait_settled(page)

    got_subject = _trigger_value(_filter_trigger(page, S.FILTER_SUBJECT), S.FILTER_SUBJECT)
    got_gs = _trigger_value(_filter_trigger(page, S.FILTER_GRADE_SECTION), S.FILTER_GRADE_SECTION)
    if (got_subject, got_gs) != (subject, grade_section):
        raise NavigationError(
            f"Filters did not stick: wanted Subject={subject!r}, Grade-Sec={grade_section!r}; "
            f"UI shows Subject={got_subject!r}, Grade-Sec={got_gs!r}."
        )


def ensure_table_view(page: Page) -> None:
    toggle = page.locator(S.DASHBOARD_TABLE_VIEW)
    if toggle.count() and toggle.first.get_attribute("data-state") != "active":
        toggle.first.click()
        wait_settled(page)


def exam_matches(row_name: str, row_exam_id: str | None, wanted: str) -> bool:
    """`wanted` may be the display name ('Unit Test 1 2025-26') or a backend id."""
    w = clean(wanted)
    return clean(row_name) == w or (row_exam_id is not None and row_exam_id == w) or clean(row_name) == format_exam_name(w)


def open_exam(page: Page, ctx: FilterContext, wanted_exam: str) -> FilterContext:
    """Click the exam's View link in the dashboard table; verify the detail page."""
    ensure_table_view(page)
    rows = page.locator('table[data-slot="table"] tbody tr')
    seen: list[str] = []
    target_link = None
    target_name = target_id = None
    for i in range(rows.count()):
        row = rows.nth(i)
        name = clean(row.locator("td").first.text_content())
        link = row.locator('a[href*="/exam/"]').first
        href = link.get_attribute("href") if link.count() else None
        exam_id = parse_qs(urlparse(href).query).get("exam", [None])[0] if href else None
        seen.append(name)
        if exam_matches(name, exam_id, wanted_exam):
            target_link, target_name, target_id = link, name, exam_id
            break
    if target_link is None:
        raise NavigationError(f"Exam '{wanted_exam}' is not listed for {ctx.subject} {ctx.grade_section}. Listed: {seen}")

    target_link.click()
    try:
        page.wait_for_url(re.compile(S.EXAM_PATH_RE))
    except PwTimeout as exc:
        raise NavigationError(f"Clicking '{target_name}' did not open an exam detail page.") from exc

    q = parse_qs(urlparse(page.url).query)
    url_ctx = {k: q.get(k, [None])[0] for k in ("grade", "section", "subject", "exam")}
    expected_ctx = {"grade": ctx.grade, "section": ctx.section, "subject": ctx.subject, "exam": target_id}
    if url_ctx != expected_ctx:
        raise NavigationError(f"Exam page opened with context {url_ctx}, expected {expected_ctx}.")

    exam_id = target_id or ""
    expected_title = f"{ctx.subject} {format_exam_name(exam_id, year=False)}"
    try:
        page.get_by_role("heading", level=1, name=expected_title, exact=True).wait_for()
    except PwTimeout as exc:
        shown = clean(page.locator("h1").first.text_content()) if page.locator("h1").count() else None
        raise NavigationError(f"Exam page heading is {shown!r}, expected {expected_title!r}.") from exc
    wait_settled(page)

    return FilterContext(
        subject=ctx.subject, grade=ctx.grade, section=ctx.section, exam_label=target_name, exam_id=exam_id
    )


def _open_list_page(page: Page, href: str, heading: re.Pattern[str] | str, ctx: FilterContext,
                    with_exam: bool) -> None:
    """Sidebar -> page; re-assert Subject/Grade-Sec (and Exams) on its own filters."""
    click_sidebar(page, href)
    try:
        page.get_by_role("heading", level=1, name=heading).filter(visible=True).first.wait_for()
    except PwTimeout as exc:
        raise NavigationError(f"{href} opened but its heading ({heading}) did not render.") from exc
    wait_hydrated(page, S.FILTER_TRIGGER)
    wait_settled(page)
    apply_dashboard_filters(page, ctx.subject, ctx.grade_section)
    if with_exam:
        if not ctx.exam_label:
            raise NavigationError(f"{href} needs an exam, but none was resolved from the dashboard.")
        select_filter(page, S.FILTER_EXAM, ctx.exam_label)
        wait_settled(page)


def open_questions_page(page: Page, ctx: FilterContext) -> None:
    # app/(dashboard)/question/page.tsx — no Exams dropdown; groups per exam
    _open_list_page(page, "/question", "Pick a Question", ctx, with_exam=False)


def open_chapters_page(page: Page, ctx: FilterContext) -> None:
    # app/(dashboard)/chapter/page.tsx — "Pick a <Subject> Chapter"
    _open_list_page(page, "/chapter", re.compile(r"Chapter$"), ctx, with_exam=True)


def open_students_page(page: Page, ctx: FilterContext) -> None:
    # app/(dashboard)/student/page.tsx
    _open_list_page(page, "/student", "Students", ctx, with_exam=True)


def back_to_students(page: Page, ctx: FilterContext) -> None:
    """From a student detail page back to the list via the sidebar (filters persist), checked."""
    click_sidebar(page, "/student")
    try:
        page.get_by_role("heading", level=1, name="Students").filter(visible=True).first.wait_for()
    except PwTimeout as exc:
        raise NavigationError("The sidebar link did not return to /student.") from exc
    wait_hydrated(page, S.FILTER_TRIGGER)
    wait_settled(page)
    shown = _trigger_value(_filter_trigger(page, S.FILTER_EXAM), S.FILTER_EXAM)
    if shown != ctx.exam_label:
        raise NavigationError(f"/student came back showing exam {shown!r}, expected {ctx.exam_label!r}.")


def parse_grade_section(value: str) -> tuple[str, str]:
    m = re.fullmatch(r"\s*(\w+)\s*-\s*(\w+)\s*", value)
    if not m:
        raise NavigationError(f"--grade-section must look like '12-C', got {value!r}.")
    return m.group(1), m.group(2)
