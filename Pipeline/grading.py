"""Numeric parsing and grading from the main experiment."""

import re
from fractions import Fraction

TOLERANCE = Fraction(1, 10**9)


def parse(a):
    s = a.strip().replace("−", "-").replace(" ", "")
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    if len(s) > 60 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:/\d+)?", s):
        return None
    try:
        return Fraction(s)
    except (ZeroDivisionError, ValueError):
        return None


def grade(value, key, alternatives=()):
    """Use an absolute tolerance on the canonical key, plus exact listed alternatives."""
    if value is None:
        return "Invalid"
    if value == key:
        return "Exact"
    if value in alternatives:
        return "Alternate"
    if abs(value - key) <= TOLERANCE:
        return "Tolerance"
    return "Miss"
