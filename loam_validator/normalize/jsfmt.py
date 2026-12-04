"""Exact Python equivalents of the JavaScript number operations LOAM uses.

Python's built-ins differ from JS in ways that change displayed values:

* round() is banker's rounding; Math.round rounds ties toward +Infinity.
* '%.2f' rounds half-even; Number.prototype.toFixed rounds half-up on the
  exact binary value (so 1.005.toFixed(2) is "1.00", not "1.01").
* str(80.0) is "80.0"; String(80) is "80".
* sum() of floats uses compensated summation since Python 3.12; JS
  reduce((a, b) => a + b) is plain left-to-right addition.

Every function here works on the exact value of the IEEE double, like V8.
"""

from __future__ import annotations

import math
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Iterable

_CTX = Context(prec=200)


def js_round(x: float) -> float:
    """Math.round — nearest integer, ties toward +Infinity."""
    if math.isnan(x) or math.isinf(x):
        return x
    with localcontext(_CTX):
        d = Decimal(x)
        floor = d.to_integral_value(rounding=ROUND_FLOOR)
        result = floor + 1 if d - floor >= Decimal("0.5") else floor
    return float(result)


def js_trunc(x: float) -> float:
    """Math.trunc."""
    if math.isnan(x) or math.isinf(x):
        return x
    return float(math.trunc(x))


def js_is_integer(x: float | int | None) -> bool:
    """Number.isInteger."""
    if x is None:
        return False
    x = float(x)
    return math.isfinite(x) and x.is_integer()


def js_to_fixed(x: float, digits: int = 0) -> str:
    """Number.prototype.toFixed(digits)."""
    x = float(x)
    if math.isnan(x):
        return "NaN"
    sign = ""
    if x < 0:
        sign, x = "-", -x
    if x >= 1e21:
        return sign + js_number_to_string(x)
    with localcontext(_CTX):
        q = Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return sign + format(q, f".{digits}f")


def js_number_to_string(x: float | int) -> str:
    """String(number) — shortest round-trip digits, JS exponent thresholds."""
    x = float(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    if x < 0:
        return "-" + js_number_to_string(-x)

    mantissa, _, exp_part = repr(x).partition("e")
    exp = int(exp_part) if exp_part else 0
    int_part, _, frac_part = mantissa.partition(".")
    all_digits = int_part + frac_part
    leading_zeros = len(all_digits) - len(all_digits.lstrip("0"))
    # n: position of the decimal point relative to the first significant digit
    n = len(int_part) + exp - leading_zeros
    digits = all_digits.lstrip("0").rstrip("0") or "0"
    k = len(digits)

    if k <= n <= 21:
        return digits + "0" * (n - k)
    if 0 < n <= 21:
        return digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return "0." + "0" * (-n) + digits
    e = n - 1
    head = digits[0] + ("." + digits[1:] if k > 1 else "")
    return f"{head}e{'+' if e >= 0 else '-'}{abs(e)}"


def js_number_of_fixed(x: float, digits: int) -> float:
    """Number(x.toFixed(digits)) — the round-then-reparse idiom LOAM uses."""
    return float(js_to_fixed(x, digits))


def js_sum(xs: Iterable[float]) -> float:
    """xs.reduce((a, b) => a + b, 0) — plain left-to-right addition."""
    total = 0.0
    for v in xs:
        total += float(v)
    return total


def js_mean(xs: list[float]) -> float:
    """LOAM's `mean`: 0 for an empty list (app/lib/dashboard.ts)."""
    return js_sum(xs) / len(xs) if xs else 0.0
