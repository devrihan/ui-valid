"""Selectors and on-screen text taken from the LOAM source.

LOAM ships no data-testid attributes, so these rely on placeholders, ARIA
roles that Radix/shadcn render, and copy from the components. When LOAM
changes a label, change it here and nowhere else.
"""

# app/(auth)/login/page.tsx
LOGIN_PATH = "/login"
LOGIN_USER_PLACEHOLDER = "Username or email"
LOGIN_PASSWORD_PLACEHOLDER = "Password"
LOGIN_SUBMIT = "Sign In"
LOGIN_FIELD_ERROR = "Username or password is incorrect"
LOGIN_BANNER_ERROR = "couldn't sign you in"  # "We couldn&apos;t sign you in"
TOKEN_COOKIE = "token"  # app/lib/auth.ts writeTokenCookie

# app/account/email/page.tsx — shown after login when the account has no email
EMAIL_PROMPT_PATH = "/account/email"
EMAIL_PROMPT_SKIP = "Skip for now"

# app/(dashboard)/layout.tsx — teacher nav: { href: '/dashboard', label: 'Exams' }
SIDEBAR_EXAMS_LINK = 'a[href="/dashboard"]'
DASHBOARD_PATH = "/dashboard"
SIGNED_IN_PATHS = ("/dashboard", "/subject", "/exams", "/grades", "/chapter", "/student", "/question")

# app/(dashboard)/dashboard/page.tsx (TeacherDashboard)
DASHBOARD_HEADING = "Exams"
DASHBOARD_EXAM_PICKER_HEADING = "Pick an exam for a detailed analysis"
DASHBOARD_TABLE_VIEW = '[role="tab"][aria-label="Table view"]'
DASHBOARD_CHART_TABS = {
    "by_exam": "By Exam",
    "by_chapter": "By Chapter",
    "by_student": "By Student",
}

# components/page-filters.tsx — Radix Select triggers render role=combobox;
# each trigger starts with its prefix label.
FILTER_TRIGGER = 'button[role="combobox"]'
FILTER_SUBJECT = "Subject:"
FILTER_GRADE_SECTION = "Grade-Sec:"
FILTER_EXAM = "Exams:"
SELECT_LISTBOX = '[role="listbox"]'
SELECT_OPTION = '[role="option"]'

# components/ui/skeleton.tsx / table.tsx
SKELETON = '[data-slot="skeleton"]'

# app/(dashboard)/exam/[examId]/page.tsx
EXAM_PATH_RE = r"/exam/\d+"
EXAM_TAB_SUMMARY = "Summary"
EXAM_TAB_ANALYSIS = "Analysis"
SECTION_AVERAGE_LABEL = "Section average"  # components/section-average-card.tsx
ANALYSIS_LOADING = "Loading section analysis…"  # components/analysis-tab.tsx
# components/analysis-chart.tsx TabBtn — plain <button>s, not role=tab
ANALYSIS_CHART_TABS = {
    "by_question": "By Question",
    "by_chapter": "By Chapter",
    "by_student": "By Student",
}

# Recharts DOM. components/slide-panels.tsx keeps every panel mounted and
# marks the off-screen ones aria-hidden="true".
VISIBLE_PANEL_CHART = '[aria-hidden="false"] .recharts-wrapper'
# Recharts 3.x renders x-axis labels in their own layer; the
# .recharts-cartesian-axis-tick groups are empty 0x0 boxes. The second
# selector covers Recharts 2.x, where labels sit inside the tick group.
CHART_X_TICK = ".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-label"
CHART_X_TICK_LEGACY = ".recharts-xAxis .recharts-cartesian-axis-tick"
CHART_GRID = ".recharts-cartesian-grid"
CHART_TOOLTIP = ".recharts-tooltip-wrapper"

# Paginated analysis tables (components/analysis-*-table.tsx)
TABLE_NEXT_PAGE = 'button[aria-label="Next page"]'
