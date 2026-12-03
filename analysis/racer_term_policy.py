#!/usr/bin/env python3
"""Official racer-term applicability policy.

The file code identifies the six-month class/performance dataset applied to a
race date.  It is not the publication month or the start of the examination
period.  BOAT RACE applies the previous October file from January through June
and the current April file from July through December.
"""
from __future__ import annotations

from datetime import date

POLICY_VERSION = "official-racer-term-effective-halfyear/v1"


def term_for_race_date(target: date) -> str:
    if not isinstance(target, date):
        raise TypeError("target must be a date")
    if target.month <= 6:
        return f"{(target.year - 1) % 100:02d}10"
    return f"{target.year % 100:02d}04"


def effective_range(term: str) -> tuple[date, date]:
    if len(term) != 4 or not term.isdigit() or term[2:] not in {"04", "10"}:
        raise ValueError("term must be YY04 or YY10")
    year = 2000 + int(term[:2])
    if term.endswith("04"):
        return date(year, 7, 1), date(year, 12, 31)
    return date(year + 1, 1, 1), date(year + 1, 6, 30)


def term_applies(term: str, target: date) -> bool:
    start, end = effective_range(term)
    return start <= target <= end
