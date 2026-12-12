"""Deterministic evidence checks (MASTER_PLAN §6.1, rubrics/source_quality.yaml).

The research stage applies these when it builds the bundle. The decision engine applies them again,
so a cached bundle cannot keep an old freshness label or an unchecked number.
"""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from navan_growth.domain.enums import EvidenceType, Freshness

# shortcut: reads the rubric from the repository tree, like routing/baseline.py; Phase 4 packaging must ship it.
_RUBRIC = yaml.safe_load((Path(__file__).resolve().parents[3] / "rubrics" / "source_quality.yaml")
                         .read_text(encoding="utf-8"))
SOURCE_QUALITY_VERSION: str = _RUBRIC["version"]
# Day windows only. "latest_financial_year" needs a filing calendar, so its label stays as research set it.
WINDOWS = {EvidenceType(k): timedelta(days=v) for k, v in _RUBRIC["freshness_days"].items() if isinstance(v, int)}

# A whole number token: not part of a date, a signed value, a decimal fraction or a longer number.
_NUMBER = re.compile(r"(?<![\w.,\-/])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w,\-/]|\.\d)")
# ADR-025: the headcount words, shared by the count, the range and the maximum: a form that only one of them reads
# would turn "fewer than 200 skilled employees" or "51 - 200 skilled employees" into a count of 200.
_STAFF = (r"(?:full[- ]?time\s+|permanent\s+)?(?:(?:highly[- ])?(?:skilled|experienced|qualified|dedicated|talented)\s+)?"
          r"(?:employees|staff|people|team members|colleagues)\b")
# A company-size range such as "51-200 employees" or "1,001 to 5,000 staff": the headcount word must follow it.
# _NUMBER refuses a number next to a hyphen, so dates, signed changes and phone numbers fail closed.
_RANGE = re.compile(r"(?<![\w.,\-/+])(\d{1,3}(?:,\d{3})+|\d+)\s*(?:-|–|—|−|to)\s*(\d{1,3}(?:,\d{3})+|\d+)"
                    r"\s+" + _STAFF, re.IGNORECASE)
# ADR-015: a single headcount is its number next to a headcount word: "120 employees", "40+ full-time staff",
# "Employees Now: 117", "headcount of 300". A number elsewhere ("Employees Now: 24 ... 500 followers") fails closed.
# ADR-025: also "8 highly skilled employees" and "NUMBER OF EMPLOYEES 27,000". After "number of employees", a year, a
# range or a row of numbers (a table) fails closed.
# Read it with _counts only: one space between words, so that long white space cannot make the search slow.
_COUNT = re.compile(r"(?<![\w.,\-/])(\d{1,3}(?:,\d{3})+|\d+)\+?\s+" + _STAFF +
                    r"|\bnumber of employees ?:? ?(?:(?:more than|over) )?(?!(?:19|20)\d\d\b)"
                    r"(\d{1,3}(?:,\d{3})+|\d+)(?![\d,]|\.\d|\s*(?:[-–—−/]|to\b)|\s+\d)"
                    r"|(?<!number of )\b(?:employees(?:\s+now)?|headcount|workforce|staff)\s*(?::|\s+of)\s*(\d{1,3}(?:,\d{3})+|\d+)(?![\d,])",
                    re.IGNORECASE)


# The excerpt names the headcount fact next to its number. Shared by extraction and the decision engine.
HEADCOUNT_WORDS = re.compile(r"\b(employees?|staff|people|headcount|workforce|team members?|colleagues)\b", re.IGNORECASE)


def freshness(kind: EvidenceType, published_at: date | None, as_of: datetime) -> Freshness | None:
    """Freshness at as_of from the rubric window. None: the type has no day window."""
    if kind not in WINDOWS:
        return None
    if published_at is None or published_at > as_of.date():
        return Freshness.UNKNOWN  # Not current because it was fetched today. A future date is not known yet.
    return Freshness.STALE if as_of.date() - published_at > WINDOWS[kind] else Freshness.CURRENT


def value_in_excerpt(value: Decimal, excerpt: str) -> bool:
    """The number is written in the excerpt (commas allowed). '1.2 million' does not match 1200000: fail closed."""
    for whole, fraction in _NUMBER.findall(excerpt):
        try:
            if Decimal(whole.replace(",", "") + fraction) == value:
                return True
        except InvalidOperation:
            continue
    return False


def count_in_excerpt(value: Decimal, excerpt: str) -> bool:
    """The single headcount is written next to a headcount word in the excerpt (ADR-015). Fail closed.
    A count of 0 ("Employees Now: 0") is an empty page, not a company size."""
    return value > 0 and value in _counts(excerpt)


def _counts(excerpt: str) -> set[Decimal]:
    return {Decimal("".join(groups).replace(",", "")) for groups in _COUNT.findall(" ".join(excerpt.split()))}  # One group matches.


def excerpt_count(excerpt: str) -> Decimal | None:
    """The one headcount written in the excerpt ("grown to 120+ people"), or None if there is none or more than one."""
    maximums = {number for number, _ in upper_bounds(excerpt)}  # ADR-020: "fewer than 100 employees" is not a count.
    found = _counts(excerpt) - maximums
    # The same checks as a model value: written as a whole number (not 200.5, not a date), not one end of a range.
    found = {n for n in found if n > 0 and value_in_excerpt(n, excerpt) and not inside_a_range(n, excerpt)}
    return found.pop() if len(found) == 1 else None


# ADR-020: a maximum headcount ("fewer than 100 employees"). Strict words exclude N; "up to" includes it.
# "No fewer than" and "not less than" are minimums: a "no" or "not" before the words cancels the match.
_UPPER = re.compile(r"(?<!\bno\s)(?<!\bnot\s)\b(fewer\s+than|less\s+than|under|below|up\s+to|no\s+more\s+than)\s+"
                    r"(\d{1,3}(?:,\d{3})+|\d+)(?![\d,]|\.\d)\s+"
                    + _STAFF, re.IGNORECASE)


def upper_bounds(excerpt: str) -> list[tuple[Decimal, Decimal]]:
    """Each maximum headcount phrase in the excerpt as (written number, largest headcount it allows)."""
    out = []
    for word, n in _UPPER.findall(excerpt):
        number = Decimal(n.replace(",", ""))
        out.append((number, number - (0 if " ".join(word.lower().split()) in ("up to", "no more than") else 1)))
    return out


def excerpt_upper_bound(excerpt: str) -> Decimal | None:
    """The largest headcount that the excerpt allows, or None. Two bounds: the smaller one (fail closed for a gate)."""
    return min((cap for _, cap in upper_bounds(excerpt)), default=None)


def inside_a_range(value: Decimal, excerpt: str) -> bool:
    """The number is one end (or inside) of a headcount range in the excerpt: a model took a point from a range."""
    return any(Decimal(a.replace(",", "")) <= value <= Decimal(b.replace(",", "")) and a != b
               for a, b in _RANGE.findall(excerpt))


# A USD amount written next to its currency: "$600,000", "US$600,000", "USD 600,000", "600,000 USD".
_USD = re.compile(r"(?:(?<![a-z])(?:us)?\$|\busd)\s?(\d{1,3}(?:,\d{3})+|\d+)(?![\d,]|\.\d)"
                  r"|(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d+)\s?(?:usd|us dollars)\b", re.IGNORECASE)
_OTHER_DOLLAR = re.compile(r"\b(?!us\$)[a-z]{1,3}\s?\$", re.IGNORECASE)  # CAD $, C$, A$, NZ$: not USD.


def usd_in_excerpt(value: Decimal, excerpt: str) -> bool:
    """The value is written as a USD amount, and no other dollar currency is in the excerpt. Fail closed."""
    if _OTHER_DOLLAR.search(excerpt):
        return False
    return any(Decimal((a or b).replace(",", "")) == value for a, b in _USD.findall(excerpt))


def range_in_excerpt(low: Decimal, high: Decimal, excerpt: str) -> bool:
    """The headcount range is written in the excerpt as "low-high employees" or "low to high staff"."""
    return any(Decimal(a.replace(",", "")) == low and Decimal(b.replace(",", "")) == high
               for a, b in _RANGE.findall(excerpt))
