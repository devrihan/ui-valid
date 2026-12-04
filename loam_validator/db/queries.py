"""SQL against loam_db, mirroring what the backend reads for each dashboard value.

Sources (aggregatedData repo, read-only reference):
  ROSTER       AnswerCropsController.getRoster      GET /api/answer-crops/roster
  EXAM_INFO    QuestionPaperController.examInfo     GET /api/question-paper/exam-info
  COMBOS       AnswerCropsController.filters        GET /api/answer-crops/filters

The validator runs these directly against PostgreSQL — the API is NOT used as
the expected-value source. Not yet executed against a real database: confirm
table/column names on first connection (`db-check --connect`).

`{school}` / `{gate}` are filled by the adapter so the optional school scope
stays parameterised (never string-interpolated values).
"""

# total_marks/total_max are per-student totals repeated on every crop row of
# that student — hence MAX(), exactly as the backend does.
ROSTER = """
SELECT roll_number,
       MAX(admission_no)        AS admission_no,
       MAX(student_name)        AS student_name,
       COUNT(*)                 AS q_count,
       MAX(student_total_marks) AS total_marks,
       MAX(student_total_max)   AS total_max
FROM student_answer_crops
WHERE grade = %(grade)s
  AND UPPER(section) = UPPER(%(section)s)
  AND exam = %(exam)s
  AND subject ILIKE %(subject)s
  {school}
GROUP BY roll_number
ORDER BY NULLIF(regexp_replace(roll_number, '\\D', '', 'g'), '')::int NULLS LAST
"""

EXAM_INFO = """
SELECT qp.exam            AS exam,
       qp.exam_date       AS exam_date,
       MAX(qp.max_marks)  AS max_marks
FROM question_papers qp
JOIN grades g     ON g.id = qp.grade_id
JOIN subjects sub ON sub.id = qp.subject_id
WHERE UPPER(g.name) = UPPER(%(grade)s)
  AND UPPER(regexp_replace(sub.name, '\\s+', ' ', 'g')) = UPPER(regexp_replace(%(subject)s, '\\s+', ' ', 'g'))
  AND qp.exam = %(exam)s
  {school_qp}
GROUP BY qp.exam, qp.exam_date
LIMIT 1
"""

# The (grade, subject, section, exam) combos the filter dropdowns are built
# from. The backend additionally trims these to the caller's grants
# (AccessGate.filterCombos); a DB-side query cannot see grants, so use it
# only for things the UI derives from combos (other sections, other exams).
COMBOS = """
SELECT DISTINCT grade, subject, section, exam
FROM student_answer_crops
WHERE grade IS NOT NULL AND subject IS NOT NULL AND section IS NOT NULL AND exam IS NOT NULL
  AND grade = %(grade)s
  AND subject = %(subject)s
  {gate}
  {school}
ORDER BY grade, subject, section, exam
"""

# Every grade / section / exam with marked papers: the run UI's dropdowns.
# No readiness gate here: the UI lists what exists, the dashboard decides what
# a run can actually open.
EXAM_SECTIONS = """
SELECT DISTINCT grade, section, exam
FROM student_answer_crops
WHERE grade IS NOT NULL AND section IS NOT NULL AND exam IS NOT NULL
  {school}
"""

# School 1's readiness gate from the /filters endpoint.
SCHOOL1_GATE = "AND (exam ILIKE '%%unit-test%%' OR exam ILIKE '%%retest%%')"

# ── Question / chapter / student-chapter metrics ─────────────────────────────
# Copied from aggregatedData with `?` turned into named parameters and
# `exam IN (?, ...)` into `= ANY(%(exams)s)`. Aggregation (and ROUND) runs in
# PostgreSQL exactly as the backend runs it; the frontend's own rounding is
# applied afterwards in Python (compare/expected.py).

# The "whole-question attemptable max" used by all three metrics: old batches
# stamp the whole-question max on every crop row (take MAX); new batches stamp
# per-sub-part maxes with 0 on the parent row (sum the sub-parts).
_WHOLE_QUESTION_MAX = """
  SELECT {exam_col} qnum,
         NULLIF(CASE WHEN parent_zero AND COALESCE(subsum, 0) > 0 THEN subsum ELSE max_any END, 0) AS {alias}
  FROM (
    SELECT {exam_col} question_number AS qnum,
           BOOL_OR(question_key !~ '\\.' AND kmax = 0) AS parent_zero,
           MAX(kmax) AS max_any,
           SUM(kmax) FILTER (WHERE question_key ~ '\\.') AS subsum
    FROM (SELECT {exam_col} question_number, question_key, MAX(max_marks) AS kmax
          FROM student_answer_crops
          WHERE grade = %(grade)s AND UPPER(section) = UPPER(%(section)s) {crop_scope} {school}
            AND max_marks IS NOT NULL AND question_number IS NOT NULL
          GROUP BY {group_km}) km
    GROUP BY {exam_col} question_number) conv
"""

# AnswerCropsController.questionStats — GET /api/answer-crops/question-stats.
# Feeds the /question page's "Class avg" (and OR-question "Marks").
QUESTION_STATS = """
WITH d AS (
  SELECT ops_student_id, question_number, COALESCE(MAX(marks), 0) AS marks
  FROM student_answer_crops
  WHERE grade = %(grade)s AND UPPER(section) = UPPER(%(section)s) AND exam = %(exam)s
    AND student_total_max > 0 AND question_number IS NOT NULL {school}
    AND subject ILIKE %(subject)s
  GROUP BY ops_student_id, question_number
), wmax AS (""" + _WHOLE_QUESTION_MAX.format(
    exam_col="", alias="wq", group_km="1, 2", school="{school}",
    crop_scope="AND exam = %(exam)s AND subject ILIKE %(subject)s",
) + """)
SELECT d.question_number AS question_number, COUNT(*) AS students,
       ROUND(AVG(d.marks)::numeric, 2) AS avg_marks, MAX(wmax.wq) AS max_marks,
       ROUND((100.0 * AVG(d.marks / wmax.wq))::numeric, 1) AS accuracy
FROM d JOIN wmax ON wmax.qnum = d.question_number
WHERE wmax.wq IS NOT NULL
GROUP BY d.question_number ORDER BY d.question_number
"""

# QuestionPaperController.getPaperQuestions — GET /api/question-paper/questions.
# The dominant paper (most questions) for the exam; chapter = the direct
# questions.chapter_id mapping first, concept -> chapter as fallback.
PAPER_QUESTIONS = """
SELECT q.id, q.question_number, q.max_marks, q.option_group,
       COALESCE(chd.name, ch.name) AS chapter_name, con.name AS concept
FROM questions q
JOIN question_papers qp ON qp.id = q.question_paper_id
JOIN grades g ON g.id = qp.grade_id
JOIN subjects sub ON sub.id = qp.subject_id
LEFT JOIN concepts con ON con.id = q.concept_id
LEFT JOIN chapters ch ON ch.id = con.chapter_id
LEFT JOIN chapters chd ON chd.id = q.chapter_id
WHERE UPPER(g.name) = UPPER(%(grade)s)
  AND UPPER(regexp_replace(sub.name, '\\s+', ' ', 'g')) = UPPER(regexp_replace(%(subject)s, '\\s+', ' ', 'g'))
  AND qp.exam = %(exam)s {school_qp}
  AND q.question_paper_id = (
    SELECT qp2.id FROM question_papers qp2
    JOIN grades g2 ON g2.id = qp2.grade_id
    JOIN subjects s2 ON s2.id = qp2.subject_id
    WHERE UPPER(g2.name) = UPPER(%(grade)s)
      AND UPPER(regexp_replace(s2.name, '\\s+', ' ', 'g')) = UPPER(regexp_replace(%(subject)s, '\\s+', ' ', 'g'))
      AND qp2.exam = %(exam)s {school_qp2}
    ORDER BY (SELECT count(*) FROM questions qq WHERE qq.question_paper_id = qp2.id) DESC
    LIMIT 1)
ORDER BY q.question_number
"""

# Shared head of chapter-stats and student-chapter-stats: dominant paper per
# exam, each whole question attributed to ONE chapter, OR-groups counted once.
_CHAPTER_HEAD = """
WITH dom AS (
  SELECT DISTINCT ON (qp.exam) qp.exam, qp.id
  FROM question_papers qp
  JOIN grades g ON g.id = qp.grade_id
  JOIN subjects s ON s.id = qp.subject_id
  WHERE UPPER(g.name) = UPPER(%(grade)s)
    AND UPPER(regexp_replace(s.name, '\\s+', ' ', 'g')) = UPPER(regexp_replace(%(subject)s, '\\s+', ' ', 'g'))
    {school_qp} AND qp.exam = ANY(%(exams)s)
  ORDER BY qp.exam, (SELECT count(*) FROM questions q WHERE q.question_paper_id = qp.id) DESC
), q AS (
  SELECT dom.exam, COALESCE(chd.name, ch.name) AS chapter, trunc(qq.question_number)::int AS qnum,
         qq.max_marks, COALESCE(NULLIF(qq.option_group, ''), 'q' || qq.id::text) AS grp
  FROM dom JOIN questions qq ON qq.question_paper_id = dom.id
  LEFT JOIN concepts con ON con.id = qq.concept_id
  LEFT JOIN chapters ch ON ch.id = con.chapter_id
  LEFT JOIN chapters chd ON chd.id = qq.chapter_id
), qn AS (
  SELECT exam, qnum, MIN(chapter) AS chapter, SUM(gmax) AS qmax FROM (
    SELECT exam, qnum, MIN(chapter) AS chapter, grp, MAX(max_marks) AS gmax
    FROM q GROUP BY exam, qnum, grp
  ) g1 GROUP BY exam, qnum
  HAVING MIN(chapter) IS NOT NULL
), cmax AS (""" + _WHOLE_QUESTION_MAX.format(
    exam_col="exam,", alias="cmax", group_km="1, 2, 3", school="{school}",
    crop_scope="AND subject ILIKE %(subject)s AND exam = ANY(%(exams)s)",
) + """), qmax AS (
  SELECT qn.exam, qn.chapter, SUM(COALESCE(cmax.cmax, qn.qmax)) AS chapter_max
  FROM qn LEFT JOIN cmax ON cmax.exam = qn.exam AND cmax.qnum = qn.qnum
  GROUP BY qn.exam, qn.chapter
)"""

_DEDUPED_MARKS = """
  FROM (SELECT DISTINCT ON (ops_student_id, exam, question_number)
               ops_student_id, exam, question_number, marks
        FROM student_answer_crops
        WHERE grade = %(grade)s AND UPPER(section) = UPPER(%(section)s) AND subject ILIKE %(subject)s
          {school} AND exam = ANY(%(exams)s)
          AND marks IS NOT NULL AND question_number IS NOT NULL
        ORDER BY ops_student_id, exam, question_number, marks DESC) c
  JOIN qn ON qn.exam = c.exam AND qn.qnum = c.question_number"""

# AnswerCropsController.chapterStats — GET /api/answer-crops/chapter-stats.
# Feeds the /chapter page and the dashboard By Chapter chart.
CHAPTER_STATS = _CHAPTER_HEAD + """, m AS (
  SELECT qn.exam, qn.chapter, c.ops_student_id, SUM(c.marks) AS got""" + _DEDUPED_MARKS + """
  GROUP BY qn.exam, qn.chapter, c.ops_student_id
), per_exam AS (
  SELECT m.exam, m.chapter, SUM(m.got) AS got, COUNT(DISTINCT m.ops_student_id) AS students
  FROM m GROUP BY m.exam, m.chapter
)
SELECT pe.chapter AS chapter,
       ROUND((100.0 * SUM(pe.got) / NULLIF(SUM(qmax.chapter_max * pe.students), 0))::numeric, 1) AS avg_pct,
       SUM(qmax.chapter_max) AS chapter_max,
       ROUND((SUM(pe.got) / NULLIF(SUM(qmax.chapter_max * pe.students), 0) * SUM(qmax.chapter_max))::numeric, 1) AS avg_marks,
       SUM(pe.students) AS student_exams
FROM per_exam pe JOIN qmax ON qmax.exam = pe.exam AND qmax.chapter = pe.chapter
GROUP BY pe.chapter ORDER BY pe.chapter
"""

# AnswerCropsController.studentChapterStats — GET /api/answer-crops/student-chapter-stats.
# Feeds the /student page's Strongest/Weakest and the student detail By Chapter chart.
STUDENT_CHAPTER_STATS = _CHAPTER_HEAD + """, marked AS (
  SELECT DISTINCT exam, ops_student_id, MAX(admission_no) OVER w AS admission_no,
         MAX(roll_number) OVER w AS roll_number
  FROM student_answer_crops
  WHERE grade = %(grade)s AND UPPER(section) = UPPER(%(section)s) AND subject ILIKE %(subject)s
    {school} AND exam = ANY(%(exams)s)
    AND marks IS NOT NULL
  WINDOW w AS (PARTITION BY exam, ops_student_id)
), got AS (
  SELECT c.exam, c.ops_student_id, qn.chapter, SUM(c.marks) AS got""" + _DEDUPED_MARKS + """
  GROUP BY c.exam, c.ops_student_id, qn.chapter
)
SELECT m.ops_student_id AS ops_student_id, MAX(m.admission_no) AS admission_no,
       MAX(m.roll_number) AS roll_number, qm.chapter AS chapter,
       SUM(COALESCE(g.got, 0)) AS got, SUM(qm.chapter_max) AS chapter_max
FROM marked m
JOIN qmax qm ON qm.exam = m.exam
LEFT JOIN got g ON g.exam = m.exam AND g.ops_student_id = m.ops_student_id AND g.chapter = qm.chapter
GROUP BY m.ops_student_id, qm.chapter
ORDER BY m.ops_student_id, qm.chapter
"""

# Cheap existence check for `db-check --connect`.
SCHEMA_CHECK = """
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_name IN ('student_answer_crops', 'question_papers', 'grades', 'subjects',
                     'questions', 'concepts', 'chapters')
ORDER BY table_name, ordinal_position
"""
