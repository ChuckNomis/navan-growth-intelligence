"""CSV parser and event split (MASTER_PLAN §3, §7).

Each row gives a LeadSubmitEvent and, if the row has activity text, a PostSignupEvent.
The post-signup event is held back: only the replay reads it (temporal isolation).
Missing values stay None. A row that fails validation goes to the error list; the other rows continue.
"""

import csv
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from navan_growth.domain.enums import Tier
from navan_growth.domain.schemas import LeadSubmitEvent, PostSignupEvent

from .entity_resolution import canonical_domain

SOURCE = "prospects_csv"
POST_SIGNUP_DAYS = 30  # The CSV text says "in the first 30 days after signup".

_GROUPED = r"(\d{1,3}(?:,\d{3})+|\d+)"  # Plain digits, or correct thousands groups.
_GBV = re.compile(rf"^\$?{_GROUPED}(\.\d{{1,2}})?$")
_COUNT = re.compile(rf"^{_GROUPED}$")
_TIER = re.compile(r"^Tier ([123])$")
# The full supplied grammar. Other text is unknown: a loose search would read "-5 travelers" as 5.
_ACTIVITY = re.compile(
    r"^(\d+) travelers?; (\d+) bookings? in the first 30 days after signup; "
    r"bookings (?:([+\-−]\d+)%|(were flat)) in days 16–30 versus days 1–15\.?$"
)


def parse_gbv(text: str) -> Decimal | None:
    """'$47,000' -> Decimal('47000'). Empty -> None. Other formats raise; a minus sign is not accepted."""
    text = text.strip()
    if not text:
        return None
    m = _GBV.match(text)
    if not m:
        raise ValueError(f"not a USD amount: {text!r}")
    return Decimal(m.group(1).replace(",", "") + (m.group(2) or ""))


def parse_count(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
    if not _COUNT.match(text):
        raise ValueError(f"not a count: {text!r}")
    return int(text.replace(",", ""))


def parse_tier(text: str) -> Tier | None:
    text = text.strip()
    if not text:
        return None
    m = _TIER.match(text)
    if not m:
        raise ValueError(f"not a tier: {text!r}")
    return Tier(int(m.group(1)))


def parse_activity(text: str) -> tuple[int, int, Decimal] | None:
    """(travelers, bookings, growth_pct), or None if the text does not match. 'flat' is 0%."""
    m = _ACTIVITY.match(text.strip())
    if not m:
        return None
    growth = Decimal(0) if m.group(4) else Decimal(m.group(3).replace("−", "-"))
    return int(m.group(1)), int(m.group(2)), growth


@dataclass(frozen=True)
class ParsedRow:
    lead: LeadSubmitEvent
    post_signup: PostSignupEvent | None  # Held back from the initial decision.


@dataclass(frozen=True)
class RowError:
    row_number: int  # 1 is the first data row.
    scenario_id: str | None
    error: str


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        reader.fieldnames = [h.strip() for h in reader.fieldnames or []]
        # An extra field is a list under the key None; parse_row rejects it inside the per-row error boundary.
        return [{k: v.strip() if isinstance(v, str) else (v or "") for k, v in r.items()} for r in reader]


def parse_row(row: dict[str, str], submitted_at: datetime) -> ParsedRow:
    """submitted_at is simulated: the CSV has no timestamps (MASTER_PLAN §3)."""
    if None in row:
        raise ValueError("row has more fields than the header")
    sid = row["scenario_id"]
    domain = canonical_domain(row["company_domain"])
    lead = LeadSubmitEvent(
        event_id=f"lead-{sid}",
        scenario_id=sid,
        company_name=row["company_name"],
        company_domain=domain,
        submitted_at=submitted_at,
        as_of=submitted_at,
        entered_gbv_usd=parse_gbv(row["entered_gbv_usd"]),
        estimated_employee_count=parse_count(row["ZI_company_size_est"]),
        estimate_as_of=None,  # The age of the enrichment estimate is unknown.
        supplied_tier=parse_tier(row["current_tier"]),
        source=SOURCE,
    )
    text = row.get("navan_travel_activity_30d_post_signup", "")
    return ParsedRow(lead, _post_signup(sid, domain, text, submitted_at) if text else None)


def _post_signup(sid: str, domain: str, text: str, submitted_at: datetime) -> PostSignupEvent:
    """Bad future text never removes or changes the lead: it gives a record with unknown values."""
    window_end = submitted_at + timedelta(days=POST_SIGNUP_DAYS)

    def event(parsed: tuple[int, int, Decimal] | None) -> PostSignupEvent:
        travelers, bookings, growth = parsed or (None, None, None)  # Unreadable is unknown, not zero.
        return PostSignupEvent(
            event_id=f"post-signup-{sid}",
            company_id=domain,
            window_start=submitted_at,
            window_end=window_end,
            observed_at=window_end,
            travelers=travelers,
            bookings=bookings,
            growth_pct=growth,
            booking_gbv_usd=None,  # Not in the supplied data.
            coverage_days=POST_SIGNUP_DAYS if parsed else None,
            raw_text=text,
        )

    try:
        return event(parse_activity(text))
    except ValidationError:  # For example growth below -100%.
        return event(None)


def parse_csv(path: Path, submitted_at: datetime) -> tuple[list[ParsedRow], list[RowError]]:
    parsed, errors = [], []
    for i, row in enumerate(read_rows(path), start=1):
        try:
            parsed.append(parse_row(row, submitted_at))
        except (ValueError, KeyError, ValidationError) as e:  # ValidationError is a ValueError; listed for the reader.
            errors.append(RowError(i, row.get("scenario_id") or None, str(e)))
    return parsed, errors
