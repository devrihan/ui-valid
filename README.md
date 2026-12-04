# LOAM UI data validator

Logs into the local LOAM frontend through its real login form, navigates the teacher
**Exams** dashboard, selects Subject / Grade-Sec / exam using the actual dropdowns and
links, and records every value the page renders: cards, tables, and chart tooltips.

PostgreSQL comparison is built but **inactive** until credentials are configured. The
validator never reads API responses as expected values.

## UI flow (taken from the LOAM source)

| Step | LOAM source | What the validator does |
|---|---|---|
| Login | `app/(auth)/login/page.tsx`, `app/lib/auth.ts` | Fills *Username or email* / *Password*, clicks **Sign In**; fails on "Username or password is incorrect" or the error banner; requires the `token` cookie; skips `/account/email` if prompted |
| Landing | `middleware.ts`, `app/lib/roles.ts` | Teachers land on `/dashboard`, leadership on `/subject`; the sidebar link to `/dashboard` (**Exams**) is clicked either way |
| Filters | `components/page-filters.tsx` | Radix selects: **Subject:** first (choosing it can move the grade), then **Grade-Sec:** (e.g. `12-C`); checks both triggers afterwards |
| Exam | `app/(dashboard)/dashboard/page.tsx` | Finds the exam's row in *Pick an exam…* and clicks **View** → `/exam/N?grade&section&subject&exam=<id>`; checks the URL context and the `<Subject> <Exam>` heading |
| Exam detail | `app/(dashboard)/exam/[examId]/page.tsx`, `components/analysis-*.tsx` | Summary tab (Section average card, remediation tables), then the Analysis tab's By Question / By Chapter / By Student charts and tables |
| Questions | `app/(dashboard)/question/page.tsx`, `app/lib/questions.ts` | Sidebar → **Questions**; re-checks Subject/Grade-Sec; opens the chosen exam's group (groups start collapsed) and reads every question row |
| Chapters | `app/(dashboard)/chapter/page.tsx`, `app/lib/chapters.ts` | Sidebar → **Chapter**; picks the exam in **Exams:**; reads the chapter table |
| Students | `app/(dashboard)/student/page.tsx`, `app/lib/students.ts` | Sidebar → **Students**; picks the exam; reads the roster table |
| Student detail | `app/(dashboard)/student/[studentId]/page.tsx` | Clicks **View** on each student, reads the **By Chapter** chart, goes back |

Values are read only after LOAM's skeletons and "Loading…" placeholders are gone.

## What is extracted

* **Dashboard:** By Exam / By Chapter / By Student chart tooltips (hovering each x-axis
  category), the assessment table (Class average, Max marks, Date, plus the exam id from
  the View link), and the grid-view cards.
* **Exam page:** heading, Section average card (value, trend, "from …" label), Summary
  tables, and the Analysis charts and tables (every page of each paginated table).
* **/question:** per question: Chapter, Concept, Class avg, Marks.
* **/chapter:** per chapter: Class average (`marks (pct%)`), Max marks.
* **/student:** per student: name, Score, Strongest, Weakest.
* **Student detail:** per student, per chapter: marks scored / chapter max (By Chapter tooltip).

Each value is saved with `page | component | item | field`, the exact display text, its
source (table cell, tooltip, card…), the URL and the filter context.

## Layout

```
loam_validator/
  ui/          Playwright only: selectors.py, auth.py, navigation.py, extract.py
  db/          PostgreSQL only: adapter.py (lazy, read-only), queries.py
  normalize/   jsfmt.py (exact JS Math.round / toFixed / String / sum),
               loam_format.py (ports of formatExamName, formatExamDate, fmtMarks, bands),
               parse.py (UI text -> numbers, for reports)
  compare/     expected.py (DB rows -> expected display strings, mirroring dashboard.ts
               and the exam page), comparator.py
  reporting.py, cli.py
tests/         unit tests; JS rounding is checked against Node/V8 output
```

## Windows CMD: setup

```bat
cd C:\Users\User\Desktop\ui-valid
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
notepad .env
```

Set `LOAM_USERNAME` and `LOAM_PASSWORD` in `.env` (a teacher account that can see the class).

## Windows CMD: run

The LOAM frontend must be running on `http://localhost:3000`.

### A whole grade (every subject × section, every exam)

```bat
.venv\Scripts\activate.bat
python -m loam_validator grade --grade 9 --workers 3
```

1. Logs in and reads the **Subject** and **Grade-Sec** dropdowns to find every grade-9 class the
   account can open (e.g. Mathematics 9-A … 9-V).
2. Runs each class in its own browser, several at once (`--workers`). Every exam the dashboard lists
   for the class is read: dashboard, exam Summary and Analysis tabs, /question, /chapter, /student and
   every student's detail page.
3. Writes `reports\<timestamp>_grade-9\report.html` and opens it.

Useful options:

* `--subjects "Mathematics,Science"` and `--sections A,B` limit the classes.
* `--exams "Unit Test 1 2026-27"` limits the exams. Separate several with `;`.
* `--resume reports\<run folder>` continues an interrupted run. Finished classes are skipped and
  failed ones are retried.
* `--max-students N` opens only N student detail pages per exam.
* `--pages` drops pages you don't need; see below.
* `--headed` shows the browsers.

A class takes about 6–7 minutes (2 exams, about 35 students). All 66 grade-9 classes take about
2½ hours with 3 workers.

### Run page (pick exam / class / section, press Run)

From Git Bash, with the prod tunnel open in another terminal (`prod_tunnel`):

```bash
./run_prod.sh ui
```

It opens `http://127.0.0.1:8765/` (only reachable from this computer). Pick an **Exam**, then
optionally **Classes** and **Sections**:

* Nothing picked: every class and section that has the exam.
* A class with no sections ticked: all of that class's sections.
* Sections ticked: only those sections, for their class. Mixes work, e.g. Class 10 (all) + 12-A.

The lists come from prod `loam_db` (classes and sections with marked papers for that exam). Press
**Run**. The page shows progress (finding class-sections, then *n of N* finished, skipped, failed)
and, when it finishes, an **Open report** button for the master report. One run at a time; a run
can be cancelled. Recent runs and their reports are listed below the form. Stopping the page
(Ctrl+C) also stops a run in progress; restart it from the CLI with `exam --resume <folder>`.

### One exam across every class (master report)

```bat
python -m loam_validator exam --exam "Preboard 1 2026-27" --workers 3
```

Against prod, run it from Git Bash with the tunnel open (`prod_tunnel`), so the DB password comes
from the secrets store: `./run_prod.sh exam --exam "Preboard 1 2026-27"`.

1. Finds every subject × class-section the account can open (all grades, or `--grades 10,12`).
2. For each one, reads only that exam's pages. A subject-section that doesn't list the exam
   didn't sit it: it is recorded as skipped, not as an error.
3. Writes `reports\<timestamp>_exam-Preboard_1_2026-27\report.html`, a **master report**:
   class cards (Class 9, 10, …) → that class's section cards → the section's detail, with every
   subject's mismatches and a subject filter.

The report covers that exam only: the dashboard rows of other exams and the dashboard's
all-exams charts (By Chapter, By Student) are left out. `--subjects`, `--sections`, `--resume`,
`--max-students`, `--pages`, `--headed` work as for `grade`. `report --run <folder>` rebuilds it.

`--exam` must match the exam name exactly as the dashboard lists it, including the year.

### One class and exam

```bat
python -m loam_validator extract --subject "Mathematics" --grade-section "12-C" --exam "Unit Test 1 2026-27"
```

* `--exam` takes the name as listed on the dashboard, or the backend exam id.
* `--pages` picks the optional pages, default all: `analysis,questions,chapters,students,student_details`.
  The dashboard and the exam Summary tab are always read.
* `--max-students N`, `--headed`, `--no-open`, `--trace` (Playwright trace).

### The report

`report.html` is a single offline file, and the command prints its `file:///` link. It contains
student names and marks, so keep it local.

* **Home:** grade → subjects → a card per section (9-A, 9-B …), each showing its issue count and a
  breakdown by type.
* **Clicking a card:** that class's checks, then its mismatches grouped by type (student marks,
  section average, chapter average, question stats, student chapter stats, chapter / question max
  marks, question mapping, display anomalies, run errors), with an exam filter and search.

Rebuild it at any time, e.g. after adding database credentials:

```bat
python -m loam_validator report --run reports\<run folder>
```

Issue types:

| Type | Meaning |
|---|---|
| Database mismatch | The page differs from PostgreSQL, computed with the frontend's own rounding. |
| Missing on page | PostgreSQL has the value but the page doesn't show it. |
| Pages disagree | Two pages show different numbers for the same thing, e.g. a question's average on /question vs the exam Analysis tab. Display rounding is tolerated. |
| Display anomaly | The page itself looks wrong: repeated chart bars or table rows, rows left on screen after paging, unreadable tooltips. |
| Run error | A step that couldn't be completed. Values behind it weren't checked. There's a screenshot in the class folder. |

The **Pages disagree** checks need no database, so the report has real content before PostgreSQL is
connected.

Each run folder contains `report.html`, `classes.json` (the plan) and `classes\<Subject>_<grade>_<section>\`
with `ui_values.json` / `.csv` and screenshots.

Exit codes: `0` ok, `2` login failed, `3` navigation failed / nothing to run, `4` extraction failed,
`5` database not configured, `1` comparison mismatches or an unexpected error.

Run the tests with:

```bat
python -m pytest -q
```

## Later: database comparison

```bat
python -m pip install -r requirements-db.txt
rem fill the LOAM_DB_* values in .env, then:
python -m loam_validator db-check            & rem shows config only, no connection
python -m loam_validator db-check --connect  & rem read-only schema check
python -m loam_validator report --run reports\<run folder>   & rem report.html with DB mismatches
python -m loam_validator compare --ui-report reports\<run folder>   & rem CSV/JSON, single-exam runs
```

`compare` writes `comparison.json` / `comparison.csv` in the run folder. Each value gets
one of these statuses:

* `PASS` / `FAIL`: the display string matches, or doesn't, the value computed from
  PostgreSQL with the frontend's own rounding and formatting.
* `NO_DB_RULE`: the value was extracted, but no database rule is written for it yet.
* `MISSING_IN_UI`: the value was expected from the database but not found on screen.
* `NOT_RUN`: the database is not configured.

**Status: never run against a real database.** The SQL is copied from the backend
(`aggregatedData`: AnswerCropsController roster / filters / question-stats / chapter-stats /
student-chapter-stats, QuestionPaperController exam-info / questions). Aggregates run in
PostgreSQL exactly as the backend computes them; only the frontend's rounding and
formatting are applied in Python. Confirm the schema with `db-check --connect` before
trusting results.

`compare` prints a table per check:

| Check | UI values compared | Database source |
|---|---|---|
| `individual_student_marks` | /student Score, Student name | `student_answer_crops` student totals (roster) |
| `section_average` | Section average card + trend; dashboard Class average; By Exam tooltips | roster totals, `question_papers.max_marks` |
| `chapter_average` | /chapter Class average; dashboard By Chapter tooltips | chapter-stats SQL |
| `question_stats` | /question Class avg | question-stats SQL |
| `student_chapter_stats` | /student Strongest / Weakest; student detail By Chapter `got/max` | student-chapter-stats SQL |
| `chapter_max_marks` | /chapter Max marks; student detail "worth N marks" | chapter-stats / student-chapter-stats |
| `question_max_marks` | /question Marks | `questions.max_marks` (OR-questions: question-stats max) |
| `question_mapping` | /question Chapter, Concept | `questions` → `chapters` / `concepts` |
| `exam_overview` | dashboard Max marks, Date, By Student bands | roster, `question_papers` |

The exam Analysis tab is extracted but has no database rule. It reads a precomputed
snapshot (`section-rm`), and the same metrics are checked on the dedicated pages above.

What is deliberately not compared, and why:

* /question Class avg for a question with no scanned-marks stat. The page falls back to
  LLM-analytics accuracy, which isn't a marks table.
* /student Strongest/Weakest for a student with no chapter rows. This also falls back to
  analytics.

### Known caveats for the comparison

* Which exams and sections are in scope comes from the UI, which trims combos to the
  account's grants. The DB side can't see grants, so the grade-comparison sentence in the
  By Exam tooltip may differ if the account can't see every section.
* Set `LOAM_DB_SCHOOL_ID` to the account's school. The backend scopes every query by it,
  and school 1 also gets the unit-test/retest readiness gate.

## Findings from the first runs (12-C Mathematics, Unit Test 1 2026-27)

* The exam **Analysis** tab shows **two different questions under each Q-number**: 49 chart
  bars and paired table rows for 28 question numbers. For example, Q1 "The domain of the function…"
  (Inverse Trigonometric Functions, 100%, 1 mark) sits next to Q1 "A function f: R+→R…" (Relations and
  Functions, 43%, 1 mark). The **/question** page lists Q1 once: Relations and Functions, 46%, 2 marks.
  Two question papers for the same exam look merged in the Analysis snapshot. The report flags this
  under `duplicate_labels` / `duplicate_rows`.

## Regenerating the JS rounding fixture

```bat
node -e "const xs=[0.5,1.5,2.5,-0.5,-2.5,1.005,2.675,8.345,99.995,37.5,80];console.log(JSON.stringify(xs.map(x=>({x:String(x),r:Math.round(x),f0:x.toFixed(0),f1:x.toFixed(1),f2:x.toFixed(2),s:String(x)}))))" > tests\data\js_truth.json
```
