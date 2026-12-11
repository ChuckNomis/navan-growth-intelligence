"""Post-signup revision by rule ID (policies/routing_policy.yaml v1.2, docs/evaluation.md §5, §7).

The synthetic cases use example.com. The CSV activity is fictional exercise data.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from navan_growth.classification.interface import load_rubrics
from navan_growth.domain.enums import (
    FollowUpAction, FollowUpPriority, ReasonCode, RevisionAction, Tier, TierAction,
)
from navan_growth.domain.schemas import Assessments, PostSignupEvent, RoutingDecision
from navan_growth.feedback.reassessment import reassess as _reassess
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.ingestion.parsing import parse_csv
from navan_growth.routing.baseline import baseline
from navan_growth.routing.decision_engine import decide

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "synthetic"
LATER = datetime(2027, 1, 10, tzinfo=UTC)


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def prior(**changes) -> RoutingDecision:
    """Synthetic v1: Tier 3 kept, R09 + M01 (NEAR_THRESHOLD), research review."""
    return RoutingDecision.model_validate_json(json.dumps(fixture("routing_decision.json") | changes))


def post(**changes) -> PostSignupEvent:
    return PostSignupEvent.model_validate_json(json.dumps(fixture("post_signup_event.json") | changes))


SIGNUP = datetime(2026, 12, 10, 9, tzinfo=UTC)  # The fixture window starts here.


def reassess(*args, signup_at=SIGNUP):
    return _reassess(*args, signup_at=signup_at)


def labels(sufficiency="sufficient", contradictions="none_detected") -> Assessments:
    a = fixture("classification_result_bedrock.json")["assessments"]
    a["evidence_sufficiency"]["label"], a["contradictions"]["label"] = sufficiency, contradictions
    return Assessments.model_validate(a)


EXPECTED = {  # docs/evaluation.md §5. The prior decision keeps the supplied tier.
    "P-002": ["P05_ADOPTION_GROWTH"],
    "P-004": ["P03_LOW_SAMPLE"],
    "P-007": ["P05_ADOPTION_GROWTH"],
    "P-009": ["P07_ADOPTION_NEAR_THRESHOLD"],
    "P-014": ["P05_ADOPTION_GROWTH"],
    "P-015": ["P04_ADOPTION_DECLINE"],
    "P-018": ["P05_ADOPTION_GROWTH", "PM01_TRAVELERS_AT_OR_ABOVE_HEADCOUNT"],
    "P-021": ["P06_CONFIRM"],
    "P-025": ["P04_ADOPTION_DECLINE"],
    "P-028": ["P05_ADOPTION_GROWTH"],
}


def test_csv_activity_rows_follow_the_evaluation_table():
    rows, _ = parse_csv(ROOT / "data" / "prospects.csv", datetime(2026, 12, 10, tzinfo=UTC))
    rubrics = load_rubrics(ROOT / "rubrics")
    seen = {}
    for norm, row in zip(normalize([r.lead for r in rows]), rows):
        # Frozen initial decision first, without the future record (no provider: baseline kept).
        first = decide(norm, baseline(row.lead), None, None, rubrics, datetime(2026, 12, 10, 1, tzinfo=UTC))
        rev = reassess(first, row.post_signup, row.lead.estimated_employee_count, None, LATER,
                       signup_at=row.lead.submitted_at)
        if row.post_signup is None:
            assert rev.action == RevisionAction.NONE and rev.rule_ids == ["P01_NO_ACTIVITY_RECORD"]
            continue
        seen[row.lead.scenario_id] = rev.rule_ids
        assert rev.new_decision is None or rev.new_decision.recommended_tier == first.recommended_tier
    assert seen == EXPECTED


def test_p05_keeps_tier_and_changes_follow_up():
    rev = reassess(prior(rule_evidence={"R09_MISSING_DATA": ["E1"]}), post(), None, None, LATER)  # 12 travelers, 40 bookings, +45%.
    assert rev.rule_ids == ["P07_ADOPTION_NEAR_THRESHOLD"]  # The fixture prior has NEAR_THRESHOLD: P07 comes first.
    assert rev.new_decision.rule_evidence == {}  # ADR-021: the initial rules no longer matched.
    assert rev.new_decision.follow_up_priority == FollowUpPriority.HIGH
    rev = reassess(prior(reason_codes=["MISSING_HEADCOUNT"]), post(), None, None, LATER)
    assert rev.rule_ids == ["P05_ADOPTION_GROWTH"] and rev.action == RevisionAction.CONFIRM
    d = rev.new_decision
    assert (d.recommended_tier, d.potential_tier, d.tier_action) == (Tier.GROWTH, Tier.PLG_CORE, TierAction.KEEP)
    assert (d.follow_up_action, d.follow_up_priority) == (FollowUpAction.SALES_QUALIFICATION, FollowUpPriority.MEDIUM)
    assert (d.version, d.prior_approved_tier, d.previous_decision_id) == (2, Tier.GROWTH, "synthetic-decision-0001")
    assert rev.follow_up_changed and not d.needs_human_approval


@pytest.mark.parametrize("bookings, travelers, low", [(9, 3, True), (10, 3, False), (10, 2, True), (0, 0, True)])
def test_p03_sample_boundaries_and_zero_is_not_missing(bookings, travelers, low):
    rev = reassess(prior(reason_codes=[]), post(bookings=bookings, travelers=travelers), None, None, LATER)
    assert (rev.rule_ids == ["P03_LOW_SAMPLE"]) == low and rev.action != RevisionAction.NONE


@pytest.mark.parametrize("growth, rule", [("-21", "P04_ADOPTION_DECLINE"), ("-20", "P04_ADOPTION_DECLINE"),
                                          ("-19", "P06_CONFIRM"), ("39", "P06_CONFIRM"),
                                          ("40", "P05_ADOPTION_GROWTH"), (None, "P06_CONFIRM"),
                                          ("0", "P06_CONFIRM")])
def test_growth_boundaries(growth, rule):
    rev = reassess(prior(reason_codes=[]), post(growth_pct=growth), None, None, LATER)
    assert rev.rule_ids == [rule]
    if rule == "P04_ADOPTION_DECLINE":  # Never a downgrade from activity alone.
        assert rev.action == RevisionAction.INVESTIGATE and rev.new_decision.tier_action == TierAction.KEEP


def test_unreadable_record_is_unknown_not_low_sample():
    rev = reassess(prior(reason_codes=[]), post(travelers=None, bookings=None, growth_pct=None), None, None, LATER)
    assert rev.rule_ids == ["P06_CONFIRM"]


def test_tier_1_growth_gets_no_potential_tier():
    p = prior(baseline_tier=1, recommended_tier=1, reason_codes=[], provisional=False, follow_up_action="ae_review")
    rev = reassess(p, post(), None, None, LATER)
    assert rev.rule_ids == ["P05_ADOPTION_GROWTH"] and rev.new_decision is None  # Nothing changes for Tier 1.


def test_pm01_travelers_at_or_above_headcount():
    rev = reassess(prior(reason_codes=[]), post(travelers=12), 12, None, LATER)
    assert rev.rule_ids[-1] == "PM01_TRAVELERS_AT_OR_ABOVE_HEADCOUNT"
    assert ReasonCode.HEADCOUNT_ESTIMATE_STALE in rev.reason_codes
    assert "PM01_TRAVELERS_AT_OR_ABOVE_HEADCOUNT" not in reassess(prior(), post(), 13, None, LATER).rule_ids


MONEY = {"booking_gbv_usd": "10000.00", "coverage_days": 30}  # Annual rate about $121,667: Tier 2. SYNTHETIC.


def test_p02_upgrade_needs_gates_and_approval():
    rev = reassess(prior(), post(**MONEY), 20, labels(), LATER)
    assert rev.rule_ids[0] == "P02_QUALIFIED_GBV_CROSSING" and rev.action == RevisionAction.UPGRADE
    d = rev.new_decision
    assert (d.recommended_tier, d.tier_action, d.needs_human_approval) == (Tier.PLG_CORE, TierAction.UPGRADE, True)


@pytest.mark.parametrize("assessments", [None, labels("partial"), labels(contradictions="material")])
def test_p02_investigates_when_the_gate_fails(assessments):
    rev = reassess(prior(), post(**MONEY), 20, assessments, LATER)
    assert rev.action == RevisionAction.INVESTIGATE and rev.new_decision.tier_action == TierAction.KEEP


def test_p02_lower_tier_is_review_and_employee_criterion_holds():
    p = prior(baseline_tier=2, recommended_tier=2, reason_codes=[], follow_up_action="onboarding_assist")
    low = {"booking_gbv_usd": "3000.00", "coverage_days": 30}  # About $36,500 a year.
    rev = reassess(p, post(**low), 42, labels(), LATER)
    assert rev.action == RevisionAction.REVIEW and rev.new_decision.recommended_tier == Tier.PLG_CORE
    rev = reassess(p, post(**low), 150, labels(), LATER)  # 150 employees: Tier 2 stays, P02 does not match.
    assert rev.rule_ids[0] != "P02_QUALIFIED_GBV_CROSSING"


@pytest.mark.parametrize("days, action", [(29, RevisionAction.INVESTIGATE), (30, RevisionAction.UPGRADE)])
# The prior decision recommended Tier 3 -> Tier 2. The cooldown counts from that change.
def test_p02_cooldown(days, action):
    decided = datetime(2026, 12, 10, 9, 6, tzinfo=UTC)
    p = prior(tier_action="upgrade", recommended_tier=2, needs_human_approval=True, reason_codes=[],
              follow_up_action="ae_review", follow_up_priority="high", provisional=False,
              last_tier_change_at="2026-12-10T09:06:00Z")
    early = {"window_end": "2026-12-20T09:00:00Z", "observed_at": "2026-12-20T10:00:00Z", "coverage_days": 10,
             "booking_gbv_usd": "14000.00"}  # About $511,000 a year: Tier 1 against the prior Tier 2.
    rev = reassess(p, post(**early), 20, labels(), decided + timedelta(days=days))
    assert rev.action == action


def test_rejects_wrong_company_and_out_of_order():
    with pytest.raises(ValueError, match="different company"):
        reassess(prior(), post(company_id="other.com"), None, None, LATER)
    with pytest.raises(ValueError, match="out of order"):
        reassess(prior(), post(), None, None, datetime(2027, 1, 1, tzinfo=UTC))


def test_cooldown_survives_a_follow_up_only_revision():
    p = prior(tier_action="upgrade", recommended_tier=2, needs_human_approval=True, reason_codes=[],
              follow_up_action="ae_review", follow_up_priority="high", provisional=False,
              last_tier_change_at="2026-12-10T09:06:00Z")
    quiet = {"window_end": "2026-12-11T09:00:00Z", "observed_at": "2026-12-11T10:00:00Z", "growth_pct": "45"}
    v2 = reassess(p, post(**quiet), 20, None, datetime(2026, 12, 11, 12, tzinfo=UTC)).new_decision
    assert v2.tier_action == TierAction.KEEP and v2.last_tier_change_at == p.last_tier_change_at
    money = {"window_end": "2026-12-12T09:00:00Z", "observed_at": "2026-12-12T10:00:00Z", "coverage_days": 2,
             "booking_gbv_usd": "3000.00", "event_id": "synthetic-post-signup-0002"}  # About $547,500 a year.
    rev = reassess(v2, post(**money), 20, labels(), datetime(2026, 12, 12, 12, tzinfo=UTC))
    assert rev.action == RevisionAction.INVESTIGATE  # Two days after the change: the cooldown holds.


def test_pm01_alone_still_records_the_refresh_task():
    p = prior(reason_codes=[], provisional=False, follow_up_action="self_service")
    rev = reassess(p, post(travelers=12, growth_pct="0"), 12, None, LATER)
    assert rev.rule_ids == ["P06_CONFIRM", "PM01_TRAVELERS_AT_OR_ABOVE_HEADCOUNT"]
    assert rev.changed_fields == ["review_triggers"] and not rev.follow_up_changed


@pytest.mark.parametrize("bookings, travelers, growth", [(0, None, "80"), (None, 0, "-30")])
def test_one_known_low_count_is_a_low_sample(bookings, travelers, growth):
    rev = reassess(prior(reason_codes=[]), post(bookings=bookings, travelers=travelers, growth_pct=growth),
                   None, None, LATER)
    assert rev.rule_ids == ["P03_LOW_SAMPLE"]


def test_annual_rate_is_not_rounded_over_the_threshold():
    money = {"booking_gbv_usd": "7397.26", "coverage_days": 27}  # $99,999.996 a year: still Tier 3.
    rev = reassess(prior(reason_codes=[]), post(**money), 20, labels(), LATER)
    assert rev.rule_ids[0] != "P02_QUALIFIED_GBV_CROSSING"


def test_p01_revision_cannot_predate_the_prior_decision():
    with pytest.raises(ValueError, match="out of order"):
        reassess(prior(), None, None, None, datetime(2000, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize("days, expected", [(5, 7), (7, 30), (30, 60), (89, 90), (90, None)])
def test_next_checkpoint_follows_the_proposed_schedule(days, expected):
    start = datetime(2026, 12, 10, 9, tzinfo=UTC)
    end = (start + timedelta(days=days)).isoformat().replace("+00:00", "Z")
    rev = reassess(prior(), post(window_end=end, observed_at=end), None, None, datetime(2027, 6, 1, tzinfo=UTC))
    assert rev.next_review_at == (None if expected is None else start + timedelta(days=expected))


def test_checkpoints_count_from_signup_not_from_a_later_window():
    later = {"window_start": "2027-02-08T09:00:00Z", "window_end": "2027-03-10T09:00:00Z",
             "observed_at": "2027-03-10T09:00:00Z"}  # Day 90 after a December 10 signup.
    assert reassess(prior(), post(**later), None, None, datetime(2027, 4, 1, tzinfo=UTC)).next_review_at is None
