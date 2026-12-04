"""SQL templates render cleanly (no DB involved)."""

import re

import pytest

from loam_validator.config import DbSettings
from loam_validator.db import queries as Q
from loam_validator.db.adapter import PostgresAdapter

TEMPLATES = ["ROSTER", "EXAM_INFO", "QUESTION_STATS", "PAPER_QUESTIONS", "CHAPTER_STATS", "STUDENT_CHAPTER_STATS"]


@pytest.mark.parametrize("school_id", [None, 7])
@pytest.mark.parametrize("name", TEMPLATES)
def test_templates_render(name, school_id):
    db = PostgresAdapter(DbSettings("h", 5432, "d", "u", "p", "prefer", school_id))
    sql, extra = db._scoped(getattr(Q, name))
    assert not re.search(r"\{\w+\}", sql), "unfilled placeholder"
    params = set(re.findall(r"%\((\w+)\)s", sql))
    assert ("school_id" in params) == (school_id is not None)
    assert set(extra) == ({"school_id"} if school_id is not None else set())
    assert sql.count("(") == sql.count(")")
    # every literal % must be escaped for psycopg
    assert not re.search(r"%(?!\(|%)", sql.replace("%%", ""))


def test_regex_literals_survive():
    assert "question_key !~ '\\.'" in Q.QUESTION_STATS
    assert "'\\s+'" in Q.CHAPTER_STATS
