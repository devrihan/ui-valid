"""JS number semantics, checked against values produced by Node/V8 (tests/data/js_truth.json).

Regenerate the fixture with the node command in README.md if cases change."""

import json
from pathlib import Path

import pytest

from loam_validator.normalize.jsfmt import (
    js_is_integer,
    js_mean,
    js_number_of_fixed,
    js_number_to_string,
    js_round,
    js_sum,
    js_to_fixed,
)

TRUTH = json.loads((Path(__file__).parent / "data" / "js_truth.json").read_text())


@pytest.mark.parametrize("case", TRUTH, ids=[c["x"] for c in TRUTH])
def test_matches_v8(case):
    x = float(case["x"])
    assert js_number_to_string(x) == case["s"]
    assert js_number_to_string(js_round(x)) == js_number_to_string(case["r"])
    assert js_to_fixed(x, 0) == case["f0"]
    assert js_to_fixed(x, 1) == case["f1"]
    assert js_to_fixed(x, 2) == case["f2"]


def test_round_ties_toward_positive_infinity():
    assert js_round(2.5) == 3 and js_round(-2.5) == -2  # Python round() gives 2 and -2
    assert js_round(0.49999999999999994) == 0  # floor(x + 0.5) would give 1


def test_to_fixed_is_exact_binary_half_up():
    assert js_to_fixed(1.005, 2) == "1.00"  # 1.005 is 1.00499999... in binary
    assert js_to_fixed(8.345, 2) == "8.35"


def test_plain_left_to_right_sum():
    # Python 3.12+ sum() is compensated and would give 1.0 here.
    assert js_sum([1e16, 1.0, -1e16]) == 0.0
    assert js_mean([]) == 0.0
    assert js_mean([1, 2]) == 1.5


def test_misc():
    assert js_is_integer(80.0) and not js_is_integer(37.5) and not js_is_integer(None)
    assert js_number_of_fixed(45.25, 1) == 45.3  # Number((45.25).toFixed(1)); 45.25 is exact
    assert js_number_to_string(js_number_of_fixed(12.0, 1)) == "12"
