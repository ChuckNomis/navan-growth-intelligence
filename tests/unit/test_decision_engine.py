"""The initial decision engine, by rule ID (policies/routing_policy.yaml v1.2, docs/evaluation.md §3, §7).

SYNTHETIC inputs at example.com. These are not research or model output.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from navan_growth.classification.interface import load_rubrics
from navan_growth.domain.enums import (
    EntityMatch, FollowUpAction, FollowUpPriority, MisalignmentRisk, Provider, ReasonCode, StageStatus, Tier,
    TierAction,
)
from navan_growth.domain.schemas import ClassificationResult, Conflict, Evidence, EvidenceBundle, LeadSubmitEvent
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.ingestion.parsing import parse_csv
from navan_growth.routing.baseline import baseline
from navan_growth.routing.baseline import POLICY
from navan_growth.routing.decision_engine import decide, resolve
from navan_growth.routing.explain import evidence_summary, tier_effect

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "synthetic"
RUBRICS = load_rubrics(ROOT / "rubrics")
AT = datetime(2026, 12, 10, 9, 10, tzinfo=UTC)
NEUTRAL = {"gbv_band": "unknown", "travel_intensity": "medium", "growth": "stable", "support_complexity": "medium",
           "evidence_sufficiency": "sufficient", "misalignment_risk": "unlikely", "contradictions": "none_detected"}


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def ev(eid: str, kind: str, value=None, unit="employees", period=None, **changes) -> dict:
    item = {
        "evidence_id": eid, "source_id": f"S-{eid}", "source_url": "https://example.com/about",
        "evidence_type": kind, "observation": "Synthetic observation.",
        "excerpt": "synthetic excerpt" if value is None else f"synthetic excerpt: {value:,} {unit}",
        "value": None if value is None else {"low": str(value), "high": str(value), "unit": unit, "period": period},
        "scope": "entity", "retrieved_at": "2026-12-10T09:02:00Z", "published_at": "2026-11-01",
        "reliability": "direct_primary", "freshness": "current", "inference_strength": "direct",
        "validation_status": "verified",
    }
    return item | changes


def run_bundle(evidence=(), conflicts=()) -> EvidenceBundle:
    data = fixture("evidence_bundle.json") | {"evidence": list(evidence), "conflicts": list(conflicts)}
    base = EvidenceBundle.model_validate_json((FIX / "evidence_bundle.json").read_text(encoding="utf-8"))
    draft = base.model_copy(update={  # model_copy does not validate; it only gives the digest.
        "evidence": [Evidence.model_validate_json(json.dumps(e)) for e in evidence],
        "conflicts": [Conflict.model_validate_json(json.dumps(c)) for c in conflicts]})
    return EvidenceBundle.model_validate_json(json.dumps(data | {"bundle_sha256": draft.compute_sha256()}))


def run(gbv="92000.00", emp=None, supplied=3, labels=None, evidence=(), conflicts=(), confirmed=True,
        cite=None, result=True):
    """Build lead, bundle and result, and decide. `cite` maps a dimension to the evidence IDs it cites."""
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": gbv, "estimated_employee_count": emp, "supplied_tier": supplied}, strict=False)
    norm = normalize([lead])[0]
    if confirmed:
        norm = norm.model_copy(update={"entity_match": EntityMatch.CONFIRMED})
    bundle = run_bundle(evidence, conflicts)
    res = None
    if result:
        r = fixture("classification_result_bedrock.json")
        r["evidence_bundle_sha256"] = bundle.bundle_sha256
        r["assessments"] = {k: {"label": v, "evidence_ids": (cite or {}).get(k, [])}
                            for k, v in (NEUTRAL | (labels or {})).items()}
        res = ClassificationResult.model_validate_json(json.dumps(r))
    return decide(norm, baseline(lead), bundle, res, RUBRICS, AT)


def test_fixture_case_r09_with_near_threshold():
    d = run()  # $92,000, unknown headcount: provisional Tier 3, 8% below $100,000.
    assert d.rule_ids == ["R09_MISSING_DATA", "M01_NEAR_THRESHOLD"]
    assert (d.recommended_tier, d.tier_action, d.provisional) == (Tier.GROWTH, TierAction.KEEP, True)
    assert (d.follow_up_action, d.follow_up_priority) == (FollowUpAction.RESEARCH_REVIEW, FollowUpPriority.LOW)
    assert d.reason_codes == [ReasonCode.MISSING_HEADCOUNT, ReasonCode.NEAR_THRESHOLD]
    assert d.misalignment_risk == MisalignmentRisk.POSSIBLE
    assert (d.status, d.authoritative_provider) == (StageStatus.OK, Provider.BEDROCK)


@pytest.mark.parametrize("kwargs", [
    {"result": False},
    {"cite": {"growth": ["E-INVENTED"]}},  # An invented citation fails result_problems.
])
def test_r01_degraded_falls_back_to_provisional_baseline(kwargs):
    d = run(gbv="300000.00", emp=200, supplied=2, **kwargs)
    assert d.rule_ids[0] == "R01_DEGRADED"
    assert (d.recommended_tier, d.tier_action, d.provisional) == (Tier.PLG_CORE, TierAction.KEEP, True)
    assert ReasonCode.PROVIDER_UNAVAILABLE in d.reason_codes
    assert (d.status, d.authoritative_provider, d.misalignment_risk) == (
        StageStatus.DEGRADED, None, MisalignmentRisk.UNKNOWN)


def test_r02_entity_uncertain_is_the_default_until_research_confirms():
    d = run(gbv="300000.00", emp=200, supplied=2, confirmed=False, labels={"growth": "rapidly_growing"})
    assert d.rule_ids[:2] == ["R02_ENTITY_UNCERTAIN", "R06_QUALIFY_GROWTH"]
    assert (d.follow_up_action, d.potential_tier, d.provisional) == (FollowUpAction.RESEARCH_REVIEW, None, True)


HEADCOUNT_200 = ev("E9", "headcount", 200)


def test_r05_headcount_crossing_upgrades_with_approval():
    d = run(gbv="47000.00", emp=24, evidence=[HEADCOUNT_200])  # Attio-shaped, synthetic.
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"
    assert (d.recommended_tier, d.tier_action, d.needs_human_approval) == (Tier.PLG_CORE, TierAction.UPGRADE, True)
    assert (d.follow_up_action, d.follow_up_priority) == (FollowUpAction.AE_REVIEW, FollowUpPriority.HIGH)
    assert d.supporting_evidence_ids == ["E9"] and d.misalignment_risk == MisalignmentRisk.LIKELY


def test_r05_supersedes_a_missing_estimate_but_provisional_stays():
    d = run(gbv="47000.00", emp=None, evidence=[HEADCOUNT_200])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.provisional  # The baseline was provisional.


@pytest.mark.parametrize("item", [
    ev("E9", "headcount", 149),                                  # Boundary: below 150.
    ev("E9", "headcount", 200, reliability="indirect_proxy"),    # A proxy that is not a LinkedIn company page.
    ev("E9", "headcount", 200, scope="group"),                   # Group, not the entity.
    ev("E9", "headcount", 200, validation_status="excerpt_mismatch"),
    ev("E9", "headcount", 200) | {"value": {"low": "150", "high": "250", "unit": "employees", "period": None}},  # Not in the excerpt.
])
def test_r05_needs_a_validated_scoped_value(item):
    d = run(gbv="47000.00", emp=24, evidence=[item])
    assert d.tier_action == TierAction.KEEP and d.recommended_tier == Tier.GROWTH


@pytest.mark.parametrize("labels", [{"contradictions": "unknown"}, {"contradictions": "material"}])
def test_tier_gate_blocks_the_upgrade(labels):
    assert run(gbv="47000.00", emp=24, evidence=[HEADCOUNT_200], labels=labels).tier_action == TierAction.KEEP


@pytest.mark.parametrize("label", ["partial", "insufficient"])
def test_a_validated_headcount_passes_the_gate_with_each_sufficiency_label(label):  # ADR-018, ADR-027
    d = run(gbv="47000.00", emp=24, evidence=[HEADCOUNT_200], labels={"evidence_sufficiency": label})
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.needs_human_approval
    assert (d.recommended_tier, d.tier_action) == (Tier.PLG_CORE, TierAction.UPGRADE)
    assert d.provisional == (label == "insufficient") == ("R09_MISSING_DATA" in d.rule_ids)


def test_insufficient_evidence_still_reviews_a_lower_headcount():  # R11 uses the same headcount gate.
    d = run(gbv="47000.00", emp=200, supplied=2, evidence=[ev("E9", "headcount", 80)],
            labels={"evidence_sufficiency": "insufficient"})
    assert d.rule_ids[0] == "R11_QUALIFIED_DOWNWARD_CROSSING" and d.tier_action == TierAction.REVIEW


@pytest.mark.parametrize("label", ["sufficient", "partial", "insufficient"])
def test_a_rejected_booking_value_does_not_hide_a_headcount_conflict(label):  # ADR-027, Codex review.
    booking = ev("E7", "booking_gbv", 600000, unit="USD", period="annual",
                 excerpt="We booked $600,000 of travel in the last year.")
    cap = ev("E8", "headcount", excerpt="The company employs fewer than 100 employees.", value=None)
    d = run(gbv="47000.00", emp=24, evidence=[booking, cap, HEADCOUNT_200], labels={"evidence_sufficiency": label})
    if label == "sufficient":  # The booking value sets Tier 1, so the headcount does not matter.
        assert d.rule_ids[0] == "R04_QUALIFIED_GBV_CROSSING" and d.recommended_tier == Tier.SLG
    else:
        assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT" and d.tier_action == TierAction.REVIEW


def test_an_uncertain_entity_still_blocks_a_headcount_upgrade():  # ADR-027: the entity check does not use the label.
    d = run(gbv="47000.00", emp=24, confirmed=False, evidence=[HEADCOUNT_200], labels={"evidence_sufficiency": "insufficient"})
    assert d.rule_ids[0] == "R02_ENTITY_UNCERTAIN" and d.tier_action == TierAction.KEEP


@pytest.mark.parametrize("label", ["partial", "insufficient"])
def test_a_booking_value_still_needs_sufficient(label):
    booking = ev("E7", "booking_gbv", 600000, unit="USD", period="annual",
                 excerpt="We booked $600,000 of travel in the last year.")
    d = run(gbv="47000.00", emp=24, evidence=[booking], labels={"evidence_sufficiency": label})
    assert "R04_QUALIFIED_GBV_CROSSING" not in d.rule_ids and d.tier_action == TierAction.KEEP
    assert run(gbv="47000.00", emp=24, evidence=[booking]).rule_ids[0] == "R04_QUALIFIED_GBV_CROSSING"


def test_a_model_label_alone_never_moves_the_tier():
    d = run(gbv="47000.00", emp=24, labels={"gbv_band": "500k_plus", "misalignment_risk": "likely"})
    assert d.recommended_tier == Tier.GROWTH and d.tier_action == TierAction.KEEP


def test_the_largest_known_minimum_wins_over_a_smaller_count():  # ADR-018: no R03 between headcounts.
    d = run(gbv="47000.00", emp=24, evidence=[ev("E8", "headcount", 100), HEADCOUNT_200])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]
    assert "R03_MATERIAL_CONFLICT" not in d.rule_ids and d.needs_human_approval


def test_r03_from_a_material_bundle_conflict():
    conflict = {"evidence_ids": ["E1", "E2"], "field": "headcount", "materiality": "material", "reason": "scope"}
    d = run(gbv="300000.00", emp=200, supplied=2, evidence=[ev("E1", "footprint"), ev("E2", "footprint")],
            conflicts=[conflict])
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT"


def test_r04_annual_usd_value_crosses_to_tier_1():
    spend = ev("E7", "booking_gbv", 600000, unit="USD", period="annual")
    d = run(gbv="460000.00", emp=280, supplied=2, evidence=[spend])
    assert d.rule_ids[0] == "R04_QUALIFIED_GBV_CROSSING"
    assert (d.recommended_tier, d.tier_action) == (Tier.SLG, TierAction.UPGRADE)
    assert d.review_triggers == []


@pytest.mark.parametrize("item", [
    ev("E7", "booking_gbv", 600000, unit="USD", period="FY2025"),     # Not annual.
    ev("E7", "spend", 600000, unit="USD", period="annual"),           # A travel budget is not bookings.
    ev("E7", "booking_gbv", 600000, unit="USD", period="annual", inference_strength="proxy"),
])
def test_r04_needs_direct_annual_booking_gbv(item):
    assert run(gbv="460000.00", emp=280, supplied=2, evidence=[item]).tier_action == TierAction.KEEP


@pytest.mark.parametrize("order", [1, -1])
def test_the_largest_count_holds_the_tier_with_a_lower_booking_gbv(order):
    # ADR-018: 200 wins over 100 in any order, so the booking GBV of $50,000 still gives Tier 2: no conflict.
    items = [ev("E8", "headcount", 100), HEADCOUNT_200, ev("E7", "booking_gbv", 50000, unit="USD", period="annual")]
    d = run(gbv="300000.00", emp=24, supplied=2, evidence=items[::order])
    assert "R03_MATERIAL_CONFLICT" not in d.rule_ids and d.recommended_tier == Tier.PLG_CORE


def test_a_newer_value_supersedes_an_older_one():
    d = run(gbv="47000.00", emp=24, evidence=[ev("E8", "headcount", 100, published_at="2026-10-01"), HEADCOUNT_200])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]


def test_r03_keeps_the_tier_when_the_conflict_cannot_change_it():
    # Greyparrot-shaped: $395,000 gives Tier 2 for any headcount.
    conflict = {"evidence_ids": ["E1", "E2"], "field": "headcount", "materiality": "material", "reason": "scope"}
    d = run(gbv="395000.00", emp=42, supplied=2, conflicts=[conflict],
            evidence=[ev("E1", "headcount", 200), ev("E2", "headcount", 300, scope="group")])
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT"
    assert (d.tier_action, d.needs_human_approval, d.provisional) == (TierAction.KEEP, False, True)


def test_unverified_conflict_operands_are_dropped():
    conflict = {"evidence_ids": ["E1", "E2"], "field": "headcount", "materiality": "material", "reason": "scope"}
    items = [ev("E1", "headcount", 100, validation_status="guardrail_blocked"),
             ev("E2", "headcount", 200, validation_status="excerpt_mismatch")]
    d = run(gbv="300000.00", emp=200, supplied=2, conflicts=[conflict], evidence=items)
    assert "R03_MATERIAL_CONFLICT" not in d.rule_ids and d.supporting_evidence_ids == []


def test_a_newer_dated_estimate_is_not_replaced_by_older_evidence():
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": "47000.00", "estimated_employee_count": 24, "estimate_as_of": "2026-12-01"}, strict=False)
    norm = normalize([lead])[0]
    assert resolve(norm, run_bundle([HEADCOUNT_200]), AT).employee_evidence is None


def test_r11_lower_recomputed_tier_is_review_never_downgrade():
    d = run(gbv="48000.00", emp=155, supplied=2, evidence=[ev("E9", "headcount", 140)])  # IMU-shaped.
    assert d.rule_ids[0] == "R11_QUALIFIED_DOWNWARD_CROSSING"
    assert (d.tier_action, d.recommended_tier) == (TierAction.REVIEW, Tier.PLG_CORE)
    assert "M05_NEAR_ABOVE_THRESHOLD" in d.rule_ids


def test_r06_growth_gives_potential_tier_and_qualification():
    d = run(gbv="47000.00", emp=24, labels={"growth": "growing"}, cite={"growth": ["E1"]},
            evidence=[ev("E1", "growth")])
    assert d.rule_ids[0] == "R06_QUALIFY_GROWTH"
    assert (d.tier_action, d.recommended_tier, d.potential_tier) == (TierAction.KEEP, Tier.GROWTH, Tier.PLG_CORE)
    assert (d.follow_up_action, d.follow_up_priority) == (FollowUpAction.SALES_QUALIFICATION, FollowUpPriority.MEDIUM)
    assert d.supporting_evidence_ids == ["E1"]


def test_r06_high_priority_near_threshold():
    d = run(gbv="460000.00", emp=280, supplied=2, labels={"growth": "growing"})
    assert d.follow_up_priority == FollowUpPriority.HIGH and ReasonCode.NEAR_THRESHOLD in d.reason_codes


def test_tier_1_gets_no_potential_tier_or_sales_qualification():
    d = run(gbv="850000.00", emp=1200, supplied=1, labels={"growth": "rapidly_growing", "travel_intensity": "high"})
    assert d.rule_ids[0] == "R10_BASELINE_SUPPORTED"
    assert (d.potential_tier, d.follow_up_action) == (None, FollowUpAction.AE_REVIEW)


def test_r06_decides_and_r07_adds_its_code():
    d = run(gbv="47000.00", emp=24, labels={"growth": "growing", "support_complexity": "high"})
    assert d.rule_ids[:2] == ["R06_QUALIFY_GROWTH", "R07_HIGH_SUPPORT_NEED"]
    assert d.follow_up_action == FollowUpAction.SALES_QUALIFICATION
    assert ReasonCode.HIGH_SUPPORT_NEED in d.reason_codes


def test_r07_high_support_need():
    d = run(gbv="47000.00", emp=24, labels={"support_complexity": "high"})
    assert d.rule_ids[0] == "R07_HIGH_SUPPORT_NEED" and d.follow_up_action == FollowUpAction.ONBOARDING_ASSIST


def test_r08_employee_criterion_only_never_downgrades():
    d = run(gbv="85000.00", emp=580, supplied=2)  # Focusrite-shaped.
    assert d.rule_ids[0] == "R08_EMPLOYEE_CRITERION_ONLY"
    assert (d.tier_action, d.recommended_tier, d.follow_up_action) == (
        TierAction.KEEP, Tier.PLG_CORE, FollowUpAction.ONBOARDING_ASSIST)


def test_r09_insufficient_evidence_makes_a_complete_baseline_provisional():
    d = run(gbv="300000.00", emp=200, supplied=2, labels={"evidence_sufficiency": "insufficient"})
    assert d.rule_ids[0] == "R09_MISSING_DATA" and d.provisional


def test_r10_supported_baseline_uses_the_default_follow_up():
    d = run(gbv="300000.00", emp=200, supplied=2)
    assert d.rule_ids == ["R10_BASELINE_SUPPORTED"]
    assert (d.follow_up_action, d.provisional, d.misalignment_risk) == (
        FollowUpAction.ONBOARDING_ASSIST, False, MisalignmentRisk.UNLIKELY)


@pytest.mark.parametrize("gbv, supplied, known", [("300000.00", 2, False), ("47000.00", 3, False), ("620000.00", 1, True)])
def test_r10_with_unknown_growth_says_so(gbv, supplied, known):
    """ADR-023 (P-019, run 20261211T234602Z). Tier 1 cannot go higher, so unknown growth does not matter there."""
    d = run(gbv=gbv, emp=24, supplied=supplied, labels={"growth": "unknown"})
    plain = run(gbv=gbv, emp=24, supplied=supplied)
    assert d.rule_ids == plain.rule_ids == ["R10_BASELINE_SUPPORTED"]
    assert d.misalignment_risk == (MisalignmentRisk.UNLIKELY if known else MisalignmentRisk.UNKNOWN)
    assert d.reason_codes == ([] if known else [ReasonCode.GROWTH_UNKNOWN]) and bool(d.uncertainties) != known
    changed = {"misalignment_risk", "reason_codes", "uncertainties"}  # Not the tier, the follow-up or provisional.
    assert d.model_dump(exclude=changed) == plain.model_dump(exclude=changed)


def test_r10_near_a_limit_keeps_the_possible_risk():
    d = run(gbv="475000.00", emp=24, supplied=2, labels={"growth": "unknown"})  # P-023-shaped.
    assert d.rule_ids == ["R10_BASELINE_SUPPORTED", "M01_NEAR_THRESHOLD"]
    assert d.misalignment_risk == MisalignmentRisk.POSSIBLE and ReasonCode.GROWTH_UNKNOWN in d.reason_codes


def test_m01_raises_priority_one_level():
    d = run(gbv="300000.00", emp=140, supplied=2, labels={"travel_intensity": "high"})
    assert d.rule_ids[0] == "R06_QUALIFY_GROWTH" and d.follow_up_priority == FollowUpPriority.HIGH


def test_m02_stale_cited_evidence_is_provisional():
    d = run(gbv="300000.00", emp=200, supplied=2, evidence=[ev("E1", "footprint", freshness="stale")],
            cite={"travel_intensity": ["E1"]})
    assert "M02_STALE_EVIDENCE" in d.rule_ids and d.provisional
    assert d.rule_evidence["M02_STALE_EVIDENCE"] == ["E1"]  # ADR-021: the stale item, for the explanation.


def test_m03_and_m05():
    d = run(gbv="520000.00", emp=10, supplied=2)
    assert d.rule_ids[-2:] == ["M03_TIER_DISCREPANCY", "M05_NEAR_ABOVE_THRESHOLD"]
    assert {ReasonCode.TIER_DISCREPANCY, ReasonCode.NEAR_THRESHOLD_ABOVE} <= set(d.reason_codes)
    assert d.recommended_tier == Tier.SLG and d.tier_action == TierAction.KEEP


def test_every_supplied_row_degrades_safely_without_a_provider():
    rows, _ = parse_csv(ROOT / "data" / "prospects.csv", datetime(2026, 12, 10, tzinfo=UTC))
    for norm, row in zip(normalize([r.lead for r in rows]), rows):
        b = baseline(row.lead)
        d = decide(norm, b, None, None, RUBRICS, AT)
        assert d.recommended_tier == b.computed_tier and d.tier_action == TierAction.KEEP
        assert d.provisional and ReasonCode.PROVIDER_UNAVAILABLE in d.reason_codes
        assert d.potential_tier is None and not d.needs_human_approval


# Open items closed after the reviews (docs/progress.md). SYNTHETIC.


def test_rule_ids_in_code_match_the_policy_yaml():
    import re
    for module, key in (("routing/decision_engine.py", "initial_rules"), ("feedback/reassessment.py", "revision_rules")):
        code = set(re.findall(r'"(P0\d_[A-Z_]+|R\d\d_[A-Z_]+)"', (ROOT / "src" / "navan_growth" / module).read_text("utf-8")))
        assert code == {r["id"] for r in POLICY[key]}  # The YAML order then sets the precedence at run time.


def test_the_number_must_be_in_the_excerpt():
    item = ev("E9", "headcount", 200, excerpt="the team grew fast this year")
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


@pytest.mark.parametrize("dates", [{"published_at": "2025-01-01", "freshness": "stale"},
                                   {"published_at": None, "freshness": "unknown"}])
def test_dates_do_not_matter_for_headcount(dates):
    """ADR-013: an old or undated official count supersedes the estimate, and it is not stale evidence."""
    d = run(gbv="47000.00", emp=24, evidence=[ev("E9", "headcount", 200, **dates)], cite={"evidence_sufficiency": ["E9"]})
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and "M02_STALE_EVIDENCE" not in d.rule_ids


def test_an_undated_larger_count_wins_over_a_dated_one():
    items = [ev("E8", "headcount", 100), ev("E9", "headcount", 200, published_at=None, freshness="unknown")]
    d = run(gbv="47000.00", emp=24, evidence=items)
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]


# Headcount ranges (ADR-013, policy v1.3). SYNTHETIC LinkedIn company page items.


def linkedin(eid: str, low: int, high: int, **changes) -> dict:
    return ev(eid, "headcount", low) | {
        "source_url": "https://www.linkedin.com/company/example", "excerpt": f"Company size {low}-{high} employees",
        "value": {"low": str(low), "high": str(high), "unit": "employees", "period": None},
        "reliability": "indirect_proxy", "inference_strength": "proxy", "published_at": None, "freshness": "unknown",
    } | changes


def test_a_range_lower_bound_at_or_above_150_is_a_crossing():
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E9", 201, 500)])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]
    assert (d.recommended_tier, d.tier_action, d.needs_human_approval) == (Tier.PLG_CORE, TierAction.UPGRADE, True)


def test_a_range_that_spans_150_is_a_recommendation_only():
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E9", 51, 200)])
    assert d.rule_ids[0] == "R12_HEADCOUNT_RANGE_SPANS" and d.supporting_evidence_ids == ["E9"]
    assert (d.tier_action, d.recommended_tier, d.potential_tier) == (TierAction.KEEP, Tier.GROWTH, Tier.PLG_CORE)
    assert (d.follow_up_action, d.follow_up_priority) == (FollowUpAction.SALES_QUALIFICATION, FollowUpPriority.MEDIUM)
    assert ReasonCode.HEADCOUNT_RANGE_SPANS_THRESHOLD in d.reason_codes and not d.needs_human_approval


def test_a_range_below_150_with_an_estimate_at_or_above_150_is_review():
    d = run(gbv="47000.00", emp=300, supplied=2, evidence=[linkedin("E9", 11, 50)])
    assert d.rule_ids[0] == "R11_QUALIFIED_DOWNWARD_CROSSING"
    assert (d.tier_action, d.recommended_tier) == (TierAction.REVIEW, Tier.PLG_CORE)


def test_a_spanning_range_does_not_contradict_an_estimate_inside_it():
    d = run(gbv="47000.00", emp=180, supplied=2, evidence=[linkedin("E9", 51, 200)])
    assert d.tier_action == TierAction.KEEP and "R12_HEADCOUNT_RANGE_SPANS" not in d.rule_ids
    assert "R11_QUALIFIED_DOWNWARD_CROSSING" not in d.rule_ids


@pytest.mark.parametrize("item", [
    linkedin("E9", 201, 201, excerpt="201 followers on LinkedIn"),  # Followers are not employees.
    linkedin("E9", 201, 500, source_url="https://boards.greenhouse.io/example"),  # A job board does not count.
    linkedin("E9", 201, 500, excerpt="Company size 201 to 500 people", scope="group"),
])
def test_only_a_linkedin_company_page_value_counts(item):
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


def test_a_linkedin_member_count_is_the_headcount_found():
    """ADR-014. LinkedIn 'Employees Now' moves the tier like any count, with the gates and human approval."""
    item = linkedin("E9", 117, 117, excerpt="Employees Now: 117")
    d = run(gbv="47000.00", emp=280, supplied=2, evidence=[item])  # Tier 2 only by employees: review.
    assert d.rule_ids[0] == "R11_QUALIFIED_DOWNWARD_CROSSING" and d.recommended_tier == Tier.PLG_CORE
    d = run(gbv="460000.00", emp=280, supplied=2, evidence=[item])  # P-009-shaped: GBV keeps Tier 2.
    assert "R11_QUALIFIED_DOWNWARD_CROSSING" not in d.rule_ids and d.tier_action == TierAction.KEEP
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E9", 197, 197, excerpt="Employees Now: 197")])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.needs_human_approval


def test_a_larger_linkedin_range_wins_over_a_smaller_official_count():  # ADR-018
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E8", 201, 500), ev("E9", "headcount", 120)])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E8"]


def test_an_official_maximum_below_150_against_a_count_of_150_or_more_is_a_conflict():
    """ADR-020, P-025-shaped. SYNTHETIC: LinkedIn 172 and the company's own "fewer than 100 employees"."""
    cap = ev("E9", "headcount", excerpt="The company employs fewer than 100 employees.", value=None)
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E8", 172, 172, excerpt="Employees Now: 172"), cap])
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT" and d.tier_action == TierAction.REVIEW
    assert "R05_HEADCOUNT_CROSSING" in d.rule_ids and d.recommended_tier == Tier(3)  # R05 matches, R03 decides.
    assert set(d.supporting_evidence_ids) >= {"E8", "E9"}
    assert d.rule_evidence["R03_MATERIAL_CONFLICT"] == ["E8", "E9"] and d.rule_evidence["R05_HEADCOUNT_CROSSING"] == ["E8"]


@pytest.mark.parametrize("excerpt", [
    "We have fewer than 200 employees.",          # A maximum is not a known minimum of 200.
    "Bionical has up to 300 staff across sites.",
    "We have fewer\nthan 200 employees.",         # A line break inside the phrase.
])
def test_a_maximum_is_never_a_count(excerpt):
    d = run(gbv="47000.00", emp=24, evidence=[ev("E9", "headcount", excerpt=excerpt, value=None)])
    assert "R05_HEADCOUNT_CROSSING" not in d.rule_ids and d.recommended_tier == Tier(3)


@pytest.mark.parametrize("excerpt", ["No fewer than 200 employees work here.", "Not less than 200 employees."])
def test_a_negated_maximum_is_a_minimum(excerpt):  # ADR-020, Codex review: these are known minimums of 200.
    d = run(gbv="47000.00", emp=24, evidence=[ev("E9", "headcount", excerpt=excerpt, value=None)])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"


def test_a_line_break_in_a_maximum_still_conflicts():
    cap = ev("E9", "headcount", excerpt="The company employs fewer\nthan 100 employees.", value=None)
    d = run(gbv="47000.00", emp=24, evidence=[linkedin("E8", 172, 172, excerpt="Employees Now: 172"), cap])
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT"


@pytest.mark.parametrize("gbv", ["300000.00", "600000.00"])
def test_a_maximum_that_cannot_change_the_tier_is_no_conflict(gbv):  # The GBV sets Tier 2 or Tier 1 alone.
    cap = ev("E9", "headcount", excerpt="The company employs fewer than 100 employees.", value=None)
    d = run(gbv=gbv, emp=24, evidence=[linkedin("E8", 172, 172, excerpt="Employees Now: 172"), cap])
    assert "R03_MATERIAL_CONFLICT" not in d.rule_ids and d.tier_action != TierAction.REVIEW


def test_a_past_maximum_beside_a_current_count_keeps_the_count():
    item = ev("E9", "headcount", 700, excerpt="We grew from fewer than 100 employees to over 700 staff.")
    d = run(gbv="47000.00", emp=24, evidence=[item])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]
    d = run(gbv="47000.00", emp=24, evidence=[item, linkedin("E8", 172, 172, excerpt="Employees Now: 172")])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"  # Not a maximum now: no conflict.


@pytest.mark.parametrize("cap", [
    "The company employs fewer than 160 employees.",  # Allows 150 to 159: no conflict.
    "Up to 150 employees work at the site.",          # Allows 150.
])
def test_a_maximum_of_150_or_more_is_no_conflict(cap):
    items = [linkedin("E8", 172, 172, excerpt="Employees Now: 172"), ev("E9", "headcount", excerpt=cap, value=None)]
    d = run(gbv="47000.00", emp=24, evidence=items)
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"


def test_a_one_side_range_above_a_spanning_range_wins():
    items = [linkedin("E8", 51, 200, reliability="direct_primary", inference_strength="direct",
                      source_url="https://example.com/about"),
             linkedin("E9", 201, 500, reliability="direct_primary", inference_strength="direct",
                      source_url="https://example.com/careers")]
    d = run(gbv="47000.00", emp=24, evidence=items)
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and "R12_HEADCOUNT_RANGE_SPANS" not in d.rule_ids


def test_same_date_as_a_dated_estimate_with_a_different_tier_is_a_conflict():
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": "47000.00", "estimated_employee_count": 24, "estimate_as_of": "2026-11-01"}, strict=False)
    res = resolve(normalize([lead])[0], run_bundle([HEADCOUNT_200]), AT)
    assert res.conflict_ids == ["E9"] and res.conflict_changes_tier and res.employee_evidence is None


def test_corroborated_values_that_give_different_tiers_are_a_conflict():
    items = [ev("E1", "headcount", 100, reliability="corroborated_independent"),
             ev("E2", "headcount", 200, reliability="corroborated_independent")]
    d = run(gbv="47000.00", emp=24, evidence=items)
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT" and d.tier_action == TierAction.REVIEW


def test_a_primary_value_resolves_a_corroborated_disagreement():
    items = [ev("E1", "headcount", 100, reliability="corroborated_independent"),
             ev("E2", "headcount", 200, reliability="corroborated_independent"), HEADCOUNT_200]
    assert run(gbv="47000.00", emp=24, evidence=items).rule_ids[0] == "R05_HEADCOUNT_CROSSING"


def test_a_same_tier_superseding_value_is_in_the_supporting_ids():
    d = run(gbv="300000.00", emp=200, supplied=2, evidence=[ev("E9", "headcount", 210)])
    assert d.rule_ids == ["R10_BASELINE_SUPPORTED"] and d.supporting_evidence_ids == ["E9"]


def test_a_baseline_from_another_lead_is_refused():
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json"), strict=False)
    other = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {"entered_gbv_usd": "900000.00"},
                                           strict=False)
    with pytest.raises(ValueError, match="baseline does not belong"):
        decide(normalize([lead])[0], baseline(other), None, None, RUBRICS, AT)


@pytest.mark.parametrize("excerpt", [".200 employees", "200,00 employees", "-200 employees", "2000 employees",
                                     "200/300 employees"])
def test_number_fragments_in_the_excerpt_do_not_count(excerpt):
    item = ev("E9", "headcount", 200, excerpt=excerpt)
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


def test_an_old_booking_value_labelled_current_does_not_supersede():
    old = ev("E7", "booking_gbv", 600000, unit="USD", period="annual", published_at="2024-01-01")
    assert run(gbv="460000.00", emp=280, supplied=2, evidence=[old]).tier_action == TierAction.KEEP


def test_a_bundle_from_after_the_decision_degrades():
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json"), strict=False)
    norm = normalize([lead])[0].model_copy(update={"entity_match": EntityMatch.CONFIRMED})
    r = ClassificationResult.model_validate_json((FIX / "classification_result_bedrock.json").read_text("utf-8"))
    bundle = EvidenceBundle.model_validate_json((FIX / "evidence_bundle.json").read_text("utf-8"))
    d = decide(norm, baseline(lead), bundle, r, RUBRICS, datetime(2026, 12, 10, 9, 0, tzinfo=UTC))  # Bundle at 09:05.
    assert d.rule_ids[0] == "R01_DEGRADED"


def test_lower_class_conflict_uses_both_fields():
    items = [ev("E1", "booking_gbv", 50000, unit="USD", period="annual", reliability="corroborated_independent"),
             ev("E2", "headcount", 100, reliability="corroborated_independent"),
             ev("E3", "headcount", 200, reliability="corroborated_independent")]
    d = run(gbv="300000.00", emp=200, supplied=2, evidence=items)
    assert d.rule_ids[0] == "R03_MATERIAL_CONFLICT" and d.provisional


def test_a_recorded_conflict_resolved_by_a_newer_primary_value_is_dropped():
    old = [ev("E1", "headcount", 100, published_at="2026-10-01"), ev("E2", "headcount", 200, published_at="2026-10-01")]
    conflict = {"evidence_ids": ["E1", "E2"], "field": "headcount", "materiality": "material", "reason": "date"}
    d = run(gbv="47000.00", emp=24, evidence=old + [ev("E9", "headcount", 210)], conflicts=[conflict])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"


# Evidence summary (ADR-013). SYNTHETIC.


def lead_of(gbv="47000.00", emp=24, supplied=3):
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": gbv, "estimated_employee_count": emp, "supplied_tier": supplied}, strict=False)
    return normalize([lead])[0]


@pytest.mark.parametrize("item, start", [
    (linkedin("E1", 201, 500), "yes: lower bound 201 of 201-500 >= 150 (Tier 3 to Tier 2"),
    (linkedin("E1", 51, 200), "no: the range 51-200 spans 150"),
    (ev("E1", "headcount", 200), "yes: count 200 >= 150"),
    (ev("E1", "headcount", 100), "no: count 100 < 150; the tier stays Tier 3"),
    (linkedin("E1", 201, 201, excerpt="Employees Now: 201"), "yes: count 201 >= 150"),
    (linkedin("E1", 201, 201, excerpt="Followers: 201"), "no: not an official count"),
    (ev("E1", "funding", 10000000, unit="USD"), "no: funding is not a tier input"),
    (ev("E1", "headcount", 200, validation_status="excerpt_mismatch"), "no: excerpt_mismatch"),
    (ev("E1", "booking_gbv", 600000, unit="USD", period="annual"), "no: annual booking value 600,000 USD"),
])
def test_tier_effect_gives_the_code_reason(item, start):
    e = Evidence.model_validate_json(json.dumps(item))
    assert tier_effect(e, lead_of(gbv="600000.00" if "booking" in start else "47000.00"), AT).startswith(start)


def test_a_range_below_150_with_a_high_estimate_is_a_review_effect():
    e = Evidence.model_validate_json(json.dumps(linkedin("E1", 11, 50)))
    assert tier_effect(e, lead_of(emp=300, supplied=2), AT).startswith("review: lower bound 11 of 11-50 < 150")


def test_evidence_summary_lists_citations_and_use():
    items = [linkedin("E1", 201, 500), ev("E2", "growth")]
    bundle = run_bundle(items)
    r = fixture("classification_result_bedrock.json")
    r["evidence_bundle_sha256"] = bundle.bundle_sha256
    r["assessments"] = {k: {"label": v, "evidence_ids": ["E2"] if k == "growth" else []} for k, v in NEUTRAL.items()}
    result = ClassificationResult.model_validate_json(json.dumps(r))
    lead = lead_of().model_copy(update={"entity_match": EntityMatch.CONFIRMED})
    lead_event = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": "47000.00", "estimated_employee_count": 24, "supplied_tier": 3}, strict=False)
    d = decide(lead, baseline(lead_event), bundle, result, RUBRICS, AT)
    rows = evidence_summary(lead, bundle, [result], d)
    assert [r["evidence_id"] for r in rows] == ["E1", "E2"]
    assert rows[0]["cited_by"] == ["not cited"] and rows[0]["used_by_decision"] and rows[0]["value"] == "201-500 employees"
    assert rows[1]["cited_by"] == ["bedrock growth: stable"] and not rows[1]["used_by_decision"]


# Codex review of ADR-013 (2026-12-11): regression tests. SYNTHETIC.


def test_a_lookalike_linkedin_host_does_not_count():
    item = linkedin("E9", 201, 500, source_url="https://linkedin.com.attacker.example/company/example")
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


@pytest.mark.parametrize("excerpt", ["We have 51 to 200 employees", "We have 51 - 200 employees"])
def test_a_point_taken_from_a_range_does_not_count(excerpt):
    item = ev("E9", "headcount", 200, excerpt=excerpt, published_at=None, freshness="unknown")
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


def test_mixed_dated_and_undated_lower_class_counts_do_not_crash():
    items = [ev("E1", "headcount", 100, reliability="indirect_proxy"),
             ev("E2", "headcount", 200, reliability="indirect_proxy", published_at=None, freshness="unknown")]
    assert run(gbv="47000.00", emp=24, evidence=items).recommended_tier == Tier.GROWTH


def test_a_newer_dated_count_still_supersedes_an_older_one_next_to_an_undated_one():
    items = [ev("E7", "headcount", 100, published_at="2026-01-01"), ev("E8", "headcount", 200),
             ev("E9", "headcount", 220, published_at=None, freshness="unknown")]
    d = run(gbv="47000.00", emp=24, evidence=items)
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and "E7" not in d.supporting_evidence_ids


@pytest.mark.parametrize("gbv, tier", [("200000.00", 2), ("600000.00", 1)])
def test_ranges_that_cannot_change_the_tier_keep(gbv, tier):
    items = [linkedin(i, lo, hi, reliability="direct_primary", inference_strength="direct",
                      source_url="https://example.com/about") for i, lo, hi in (("E8", 51, 200), ("E9", 201, 500))]
    d = run(gbv=gbv, emp=24, supplied=tier, evidence=items)
    assert d.tier_action == TierAction.KEEP and "R03_MATERIAL_CONFLICT" not in d.rule_ids


def test_tier_effect_respects_a_dated_estimate():
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": "47000.00", "estimated_employee_count": 24, "estimate_as_of": "2026-12-01"}, strict=False)
    e = Evidence.model_validate_json(json.dumps(ev("E1", "headcount", 200)))
    assert tier_effect(e, normalize([lead])[0], AT).startswith("no: published 2026-11-01, not newer")


# Codex review of ADR-014 and ADR-015 (2026-12-11): regression tests. SYNTHETIC.


@pytest.mark.parametrize("item", [
    linkedin("E9", 500, 500, excerpt="Employees Now: 24 and 500 followers"),       # F1: the number is a follower count.
    linkedin("E9", 200, 200, excerpt="Company size 51—200 employees"),          # F3: an em dash range.
    linkedin("E9", 200, 200, excerpt="Company size: 51 to 200 full-time employees"),  # F3: a word inside the range.
    ev("E9", "headcount", 200, excerpt="Its data team of 200 grew fast"),            # No headcount word next to it.
])
def test_a_single_count_needs_its_headcount_word_next_to_it(item):
    assert run(gbv="47000.00", emp=24, evidence=[item]).tier_action == TierAction.KEEP


def test_a_larger_linkedin_count_wins_over_an_official_careers_page_count():  # ADR-018 (P-020 shape)
    careers = ev("E8", "headcount", 120, source_url="https://example.com/careers", reliability="indirect_proxy",
                 excerpt="We have 120 employees in London.")
    d = run(gbv="47000.00", emp=24, evidence=[careers, linkedin("E9", 500, 500, excerpt="Employees Now: 500")])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]


# ADR-018: the LinkedIn link by code and the count read from the excerpt. SYNTHETIC.


def test_a_linked_linkedin_page_counts_when_the_model_set_scope_unknown():  # P-025, P-026 shape
    item = linkedin("E9", 176, 176, excerpt="Employees\nNow: 176", scope="unknown", reliability="weak_unknown")
    d = run(gbv="18000.00", emp=None, evidence=[item])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]


def test_an_unlinked_linkedin_page_with_scope_unknown_does_not_count():
    item = linkedin("E9", 176, 176, excerpt="Employees\nNow: 176", scope="unknown", reliability="weak_unknown",
                    source_url="https://www.linkedin.com/company/other-studio")
    assert "R05_HEADCOUNT_CROSSING" not in run(gbv="18000.00", emp=None, evidence=[item]).rule_ids


def test_a_headcount_without_a_value_uses_the_one_count_in_its_excerpt():
    item = ev("E9", "headcount", excerpt="The team has recently grown to 200+ people") | {"value": None}
    d = run(gbv="47000.00", emp=24, evidence=[item])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and d.supporting_evidence_ids == ["E9"]


@pytest.mark.parametrize("excerpt, count", [("grown to 120+ people", 120), ("Employees\nNow: 176", 176),
                                            ("from 50 employees to 200 employees", None), ("a staff of over 700", None),
                                            ("Employees Now: 0", None), ("Headcount: 200.5 employees", None),
                                            ("Headcount: 2026/11/01", None), ("51-200 employees", None),
                                            # ADR-025: P-021, P-036, P-005, then a table, a year and a range.
                                            ("NUMBER OF EMPLOYEES 27,000", 27000), ("We employ 8 highly skilled employees", 8),
                                            ("Number of employees More than 300", 300),
                                            ("Number of employees 2025 2024 27,000", None), ("Number of employees 5 1,200", None),
                                            ("Number of employees 2025", None), ("Number of employees: 51-200", None),
                                            ("Number of employees 51 – 200", None), ("Number of employees 51 to 200", None),
                                            ("Number of employees fewer than 100", None),
                                            # Codex review of ADR-025: a maximum, a range and the colon forms.
                                            ("fewer than 200 highly skilled employees", None),
                                            ("51 - 200 highly skilled employees", None), ("51 - 200 team members", None),
                                            ("NUMBER OF EMPLOYEES: 2025", None), ("Number of employees: 5 1,200", None),
                                            ("Number of\nemployees: 1,200", 1200)])
def test_excerpt_count(excerpt, count):
    from decimal import Decimal
    from navan_growth.research.validation import excerpt_count
    assert excerpt_count(excerpt) == (None if count is None else Decimal(count))


@pytest.mark.parametrize("url, linked", [
    ("https://uk.linkedin.com/company/bionical-limited", True), ("https://www.linkedin.com/company/example-ltd", True),
    ("https://www.linkedin.com/company/acme-retail", True), ("https://www.linkedin.com/company/example-studio", False),
    ("https://example.com/company/example", False), ("https://www.linkedin.com/company/example/people", False),
    ("https://www.linkedin.com/company/acme-retail-ltd.", True)])
def test_linked_company_page(url, linked):
    from navan_growth.research.tools import linked_company_page
    domain = "bionical.com" if "bionical" in url else "example.com"
    assert linked_company_page(url, domain, "Acme Retail Ltd.") is linked


@pytest.mark.parametrize("excerpt", ["Gradient Labs has grown to over 40 employees", "Employees\nNow: 40",
                                     "a headcount of 40", "40+ full-time staff"])
def test_count_in_excerpt_keeps_the_known_forms(excerpt):
    from decimal import Decimal
    from navan_growth.research.validation import count_in_excerpt
    assert count_in_excerpt(Decimal(40), excerpt)


def test_a_linkedin_count_of_zero_gives_no_review():
    item = linkedin("E9", 0, 0, excerpt="Employees Now: 0")
    d = run(gbv="47000.00", emp=280, supplied=2, evidence=[item])
    assert "R11_QUALIFIED_DOWNWARD_CROSSING" not in d.rule_ids and d.tier_action == TierAction.KEEP


def test_a_zero_count_makes_no_conflict_in_the_lower_class_scan():
    zero = ev("E1", "headcount", 0, reliability="corroborated_independent", excerpt="Employees Now: 0")
    d = run(gbv="300000.00", emp=200, supplied=2, evidence=[zero, ev("E2", "headcount", 200,
                                                                    reliability="corroborated_independent")])
    assert "R03_MATERIAL_CONFLICT" not in d.rule_ids


def test_a_recorded_conflict_between_eligible_headcounts_is_resolved_by_the_largest():  # Codex review of ADR-018
    conflict = {"evidence_ids": ["E8", "E9"], "field": "headcount", "materiality": "material", "reason": "values differ"}
    d = run(gbv="47000.00", emp=24, evidence=[ev("E8", "headcount", 100), HEADCOUNT_200], conflicts=[conflict])
    assert d.rule_ids[0] == "R05_HEADCOUNT_CROSSING" and "R03_MATERIAL_CONFLICT" not in d.rule_ids


def test_the_classifier_sees_and_may_cite_a_linked_linkedin_item_of_unknown_scope():  # Codex review of ADR-018
    from navan_growth.classification.interface import render_input
    item = linkedin("E9", 176, 176, excerpt="Employees\nNow: 176", scope="unknown", reliability="weak_unknown")
    lead = LeadSubmitEvent.model_validate(fixture("lead_submit_event.json") | {
        "entered_gbv_usd": "18000.00", "estimated_employee_count": None, "supplied_tier": 3}, strict=False)
    rendered = json.loads(render_input(normalize([lead])[0], run_bundle([item])))["evidence_bundle"]["evidence"]
    assert [(e["evidence_id"], e["scope"]) for e in rendered] == [("E9", "entity")]
    d = run(gbv="18000.00", emp=None, evidence=[item], cite={"evidence_sufficiency": ["E9"]})
    assert "R01_DEGRADED_FALLBACK" not in d.rule_ids and d.rule_ids[0] == "R05_HEADCOUNT_CROSSING"


@pytest.mark.parametrize("excerpt, value, rule", [
    ("We have fewer than 200 highly skilled employees", 200, None),
    ("We have 51 - 200 highly skilled employees", 200, None),
    ("We have 200 highly skilled employees", 200, "R05_HEADCOUNT_CROSSING"),
])
def test_a_maximum_or_a_range_end_is_no_upgrade(excerpt, value, rule):
    """Codex review of ADR-025. SYNTHETIC: with the value of the model, and without it."""
    item = ev("E9", "headcount", excerpt=excerpt)
    for v in ({"low": str(value), "high": str(value), "unit": "employees", "period": None}, None):
        d = run(gbv="47000.00", emp=24, evidence=[item | {"value": v}])
        assert ("R05_HEADCOUNT_CROSSING" in d.rule_ids) == (rule is not None)


def test_long_white_space_does_not_slow_the_count():
    import time
    from navan_growth.research.validation import excerpt_count
    start = time.perf_counter()
    assert excerpt_count("number of employees" + " " * 50_000 + "x") is None
    assert time.perf_counter() - start < 2
