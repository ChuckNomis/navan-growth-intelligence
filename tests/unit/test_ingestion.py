"""CSV parser, event split, entity resolution and the §1.1 baseline (MASTER_PLAN §12.1 C)."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from navan_growth.domain.enums import EntityMatch, ReasonCode, Tier
from navan_growth.ingestion.entity_resolution import DUPLICATE_DOMAIN, DUPLICATE_EVENT, canonical_domain, normalize
from navan_growth.ingestion.parsing import parse_activity, parse_count, parse_csv, parse_gbv, parse_row
from navan_growth.routing.baseline import baseline, compute_tier

ROOT = Path(__file__).resolve().parents[2]
AT = datetime(2026, 12, 10, 9, tzinfo=UTC)
ROW = {
    "scenario_id": "S-900", "company_name": "Example", "company_domain": "example.com",
    "entered_gbv_usd": "$92,000", "ZI_company_size_est": "", "current_tier": "Tier 3",
    "navan_travel_activity_30d_post_signup": "",
}


@pytest.mark.parametrize("gbv, emp, expected", [
    (Decimal(99_999), 149, (Tier.GROWTH, False)),
    (Decimal(99_999), 150, (Tier.PLG_CORE, False)),
    (Decimal(100_000), 1, (Tier.PLG_CORE, False)),
    (Decimal(499_999), None, (Tier.PLG_CORE, False)),
    (Decimal(500_000), 10, (Tier.SLG, False)),
    (Decimal(500_000), None, (Tier.SLG, False)),  # Tier 1 first; a missing count cannot change it.
    (Decimal(5_000), None, (Tier.GROWTH, True)),
    (None, 200, (Tier.PLG_CORE, True)),  # §1.1 example: missing GBV + 200 employees.
    (None, 20, (Tier.GROWTH, True)),     # §1.1 example: missing GBV + 20 employees.
    (None, None, (Tier.GROWTH, True)),
])
def test_baseline_boundaries(gbv, emp, expected):
    assert compute_tier(gbv, emp) == expected


def test_supplied_csv_parses_and_splits():
    rows, errors = parse_csv(ROOT / "data" / "prospects.csv", AT)
    assert errors == []
    assert len(rows) == 43
    assert sum(r.lead.estimated_employee_count is None for r in rows) == 20
    posts = [r.post_signup for r in rows if r.post_signup]
    assert len(posts) == 10 and all(p.travelers is not None for p in posts)
    assert "navan_travel_activity_30d_post_signup" not in rows[0].lead.model_dump()
    # The supplied data has no tier discrepancy (docs/dataset_profile.md).
    assert all(not baseline(r.lead).tier_discrepancy for r in rows)
    attio = next(r for r in rows if r.lead.scenario_id == "P-002")
    assert attio.lead.entered_gbv_usd == Decimal("47000")
    assert attio.lead.supplied_tier == Tier.GROWTH
    assert (attio.post_signup.travelers, attio.post_signup.bookings, attio.post_signup.growth_pct) == (6, 21, 80)


def test_baseline_reason_codes_and_discrepancy():
    b = baseline(parse_row({**ROW, "current_tier": "Tier 2"}, AT).lead)
    assert b.computed_tier == Tier.GROWTH and b.supplied_tier == Tier.PLG_CORE
    assert b.provisional and b.tier_discrepancy
    assert b.reason_codes == [ReasonCode.MISSING_HEADCOUNT, ReasonCode.TIER_DISCREPANCY]


@pytest.mark.parametrize("text, value", [("$47,000", Decimal(47000)), ("120000", Decimal(120000)),
                                         ("$1,234.5", Decimal("1234.5")), ("", None)])
def test_parse_gbv(text, value):
    assert parse_gbv(text) == value


@pytest.mark.parametrize("text", ["-$5,000", "$47,00", "47k", "€5,000"])
def test_parse_gbv_rejects(text):
    with pytest.raises(ValueError):
        parse_gbv(text)


TAIL = " in the first 30 days after signup; bookings {} in days 16–30 versus days 1–15."


@pytest.mark.parametrize("text, expected", [
    ("1 traveler; 4 bookings" + TAIL.format("were flat"), (1, 4, 0)),
    ("5 travelers; 19 bookings" + TAIL.format("−22%"), (5, 19, -22)),  # U+2212 minus sign.
    ("-5 travelers; 19 bookings" + TAIL.format("+5%"), None),
    ("1.5 travelers; 19 bookings" + TAIL.format("+5%"), None),
    ("1,005 travelers; 19 bookings" + TAIL.format("+5%"), None),
    ("5 travelers; 19 bookings" + TAIL.format("were not flat"), None),
    ("5 travelers; 19 bookings in the first 60 days after signup; bookings +5% in days 16–30 versus days 1–15.", None),
])
def test_parse_activity(text, expected):
    assert parse_activity(text) == expected


def test_bad_future_text_does_not_change_the_lead():
    good = parse_row({**ROW, "navan_travel_activity_30d_post_signup": "5 travelers; 19 bookings" + TAIL.format("+5%")}, AT)
    bad = parse_row({**ROW, "navan_travel_activity_30d_post_signup": "5 travelers; 19 bookings" + TAIL.format("-101%")}, AT)
    assert good.lead == bad.lead == parse_row(ROW, AT).lead
    assert bad.post_signup.growth_pct is None and bad.post_signup.raw_text.endswith("1–15.")


@pytest.mark.parametrize("text, value", [("1,200", 1200), ("0", 0), ("150", 150), ("", None)])
def test_parse_count(text, value):
    assert parse_count(text) == value


@pytest.mark.parametrize("text", ["1,50", "15,0", "150,", ",,,", "-5", "1.5"])
def test_parse_count_rejects(text):
    with pytest.raises(ValueError):
        parse_count(text)


def test_unreadable_activity_is_unknown():
    post = parse_row({**ROW, "navan_travel_activity_30d_post_signup": "some bookings"}, AT).post_signup
    assert (post.travelers, post.bookings, post.growth_pct) == (None, None, None)  # Unknown, not zero.
    assert post.raw_text == "some bookings"


def test_bad_row_goes_to_errors(tmp_path):
    csv_file = tmp_path / "p.csv"
    header = "scenario_id,company_name,company_domain,entered_gbv_usd,ZI_company_size_est,current_tier \n"
    body = 'S-1,A,a.com,"$1,000",,Tier 3\nS-2,B,b.com,-5,,Tier 3\nS-3,C,c.com,1,,Tier 3,extra\nS-4,D,d.com,1,,Tier 3\n'
    csv_file.write_text(header + body, encoding="utf-8")
    rows, errors = parse_csv(csv_file, AT)
    assert [r.lead.scenario_id for r in rows] == ["S-1", "S-4"]
    assert [(e.row_number, e.scenario_id) for e in errors] == [(2, "S-2"), (3, "S-3")]


@pytest.mark.parametrize("text", ["https://WWW.Example.com/about", "example.com.", " example.com "])
def test_canonical_domain(text):
    assert canonical_domain(text) == "example.com"


def test_duplicate_domain_is_flagged_not_merged_and_differs_from_duplicate_event():
    a = parse_row(ROW, AT).lead
    b = parse_row({**ROW, "scenario_id": "S-901"}, AT).lead
    c = parse_row({**ROW, "company_domain": "other.com", "scenario_id": "S-902"}, AT).lead
    out = normalize([a, b, c, c])
    assert len(out) == 4
    assert out[0].validation_flags == [DUPLICATE_DOMAIN]
    assert out[2].validation_flags == [DUPLICATE_EVENT]
    assert {n.entity_match for n in out} == {EntityMatch.UNCERTAIN}  # Only research confirms the identity.
