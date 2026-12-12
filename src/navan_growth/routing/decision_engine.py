"""The deterministic initial decision (MASTER_PLAN §9, policies/routing_policy.yaml, ADR-004).

Stages:
  1. Resolve evidence: a verified, dated, current, direct, direct_primary, entity-scoped single value supersedes
     the entered GBV (only booking_gbv, never a budget). For headcount (ADR-013, ADR-018) dates do not matter: every
     official or LinkedIn company-page count or range is a known minimum, and the largest one supersedes the estimate
     when it is on one side of 150. A range that spans 150 gives R12 only. Booking values that give different
     baselines are an unresolved conflict.
  2. Tier gate: R04, R05 and R11 need the evidence_gates and a superseding value. A model label alone never moves a tier.
  3. Rules in policy order: the first match sets tier_action and the follow-up; each later match adds its reason codes.
  4. Modifiers and derived fields: reason codes, priority, provisional, risk, uncertainties, review triggers.

The classifier result gives rubric labels only. This module sets the tier and the follow-up.
M04 (duplicate event) is not here: the idempotency repository returns the stored decision before this runs.
"""

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from navan_growth.classification.interface import RubricSet, result_problems
from navan_growth.domain.enums import (
    ClassificationStatus,
    ConflictMateriality,
    Contradictions,
    EntityMatch,
    EntityScope,
    EvidenceSufficiency,
    EvidenceType,
    FollowUpAction,
    FollowUpPriority,
    Freshness,
    Growth,
    InferenceStrength,
    MisalignmentRisk,
    ReasonCode,
    Reliability,
    SourceType,
    StageStatus,
    SupportComplexity,
    Tier,
    TierAction,
    TravelIntensity,
    ValidationStatus,
)
from navan_growth.domain.schemas import (
    Assessments,
    BaselineDecision,
    ClassificationResult,
    Evidence,
    EvidenceBundle,
    NormalizedLead,
    RoutingDecision,
    ValueRange,
)

from navan_growth.research.tools import effective_scope, on_domain, source_type
from navan_growth.research.validation import (
    HEADCOUNT_WORDS, count_in_excerpt, excerpt_count, excerpt_upper_bound, freshness, inside_a_range, range_in_excerpt,
    upper_bounds, value_in_excerpt)

from .baseline import POLICY, POLICY_VERSION, TIER_1_GBV, TIER_2_EMPLOYEES, TIER_2_GBV, baseline, compute_tier

_params = POLICY["parameters"]
_near = _params["near_threshold"]
_BELOW = Decimal(100 - _near["gbv_pct_below"]) / 100
_BELOW_EMP = Decimal(100 - _near["employees_pct_below"]) / 100
_ABOVE = Decimal(100 + _near["pct_above"]) / 100
_GATE_SUFFICIENCY = {EvidenceSufficiency(v) for v in _params["evidence_gates"]["evidence_sufficiency"]}
_GATE_HEADCOUNT_SUFFICIENCY = {EvidenceSufficiency(v) for v in _params["evidence_gates"]["headcount_evidence_sufficiency"]}
_GATE_CONTRADICTIONS = {Contradictions(v) for v in _params["evidence_gates"]["contradictions"]}
_DEFAULT_FOLLOW_UP = {Tier(k): FollowUpAction(v) for k, v in POLICY["default_follow_up_by_tier"].items()}
INITIAL_RULE_ORDER = [r["id"] for r in POLICY["initial_rules"]]  # The YAML list order is the precedence.
# The fallback matches only when nothing else does, so it must be last; a reorder must not change its meaning.
assert INITIAL_RULE_ORDER[-1] == "R10_BASELINE_SUPPORTED", "R10 must be the last initial rule"
_PRIORITY = [FollowUpPriority.LOW, FollowUpPriority.MEDIUM, FollowUpPriority.HIGH]

_UNCERTAINTY_TEXT = {
    ReasonCode.MISSING_GBV: "The entered GBV is missing.",
    ReasonCode.MISSING_HEADCOUNT: "The employee count is unknown.",
    ReasonCode.NEAR_THRESHOLD: "An input is within the near band below a tier threshold.",
    ReasonCode.NEAR_THRESHOLD_ABOVE: "The tier depends on one value within the near band above its threshold.",
    ReasonCode.ENTITY_UNCERTAIN: "The sources are not confirmed to describe the company at this domain.",
    ReasonCode.CONFLICTING_EVIDENCE: "A material contradiction is not resolved.",
    ReasonCode.STALE_EVIDENCE: "Cited evidence is older than its freshness window.",
    ReasonCode.PROVIDER_UNAVAILABLE: "No valid classifier result. The decision is the baseline.",
    ReasonCode.TIER_DISCREPANCY: "The supplied tier differs from the computed baseline.",
    ReasonCode.GROWTH_UNKNOWN: "No current public evidence shows if the company is growing.",
    ReasonCode.HEADCOUNT_RANGE_SPANS_THRESHOLD: "A cited headcount range spans the 150-employee threshold.",
}


# Stage 1: resolve evidence ---------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    gbv: Decimal | None  # Entered GBV, or the superseding validated annual booking GBV.
    employees: int | None
    gbv_evidence: Evidence | None = None
    employee_evidence: Evidence | None = None
    conflict_ids: list[str] = field(default_factory=list)  # Unresolved, verified operands only.
    conflict_changes_tier: bool = False  # R03: review if true, keep if the tier is the same for every value.
    employee_range: Evidence | None = None  # R12: a range that spans 150. It supersedes nothing.


def _values(items: list[Evidence], as_of: datetime, kind: EvidenceType, unit: str, period: str | None,
            reliability: Reliability = Reliability.DIRECT_PRIMARY) -> list[Evidence]:
    """Comparable single values of one reliability class. Only direct_primary values supersede an input.

    A range is never used as a count (rubrics/source_quality.yaml). The number must be in the excerpt:
    `verified` checks the excerpt against the page, this checks the extracted number against the excerpt.
    """
    return [
        e for e in items
        if e.evidence_type == kind
        and e.validation_status == ValidationStatus.VERIFIED
        and e.reliability == reliability
        and e.inference_strength == InferenceStrength.DIRECT
        # Headcount has no window (ADR-013); this lower-class conflict scan still compares dated values only.
        and (kind == EvidenceType.HEADCOUNT and e.published_at is not None
             or e.freshness == Freshness.CURRENT  # The schema allows current only with a publication date.
             and freshness(e.evidence_type, e.published_at, as_of) == Freshness.CURRENT)  # Still current at as_of.
        and e.scope == EntityScope.ENTITY
        and e.value is not None
        and e.value.low == e.value.high
        and e.value.low >= 0
        and e.value.unit.strip().lower() == unit
        and (period is None or (e.value.period or "").strip().lower() == period)
        and (value_in_excerpt(e.value.low, e.excerpt) if kind != EvidenceType.HEADCOUNT  # ADR-015: no 0, word next to it.
             else count_in_excerpt(e.value.low, e.excerpt) and e.value.low == e.value.low.to_integral_value())
    ]


_BOOKING = (EvidenceType.BOOKING_GBV, "usd", "annual")


def _with_count(e: Evidence) -> Evidence:
    """ADR-018: a headcount item without a value ("grown to 120+ people") gets the one count written in its excerpt."""
    if e.evidence_type != EvidenceType.HEADCOUNT or e.value is not None or (n := excerpt_count(e.excerpt)) is None:
        return e
    return e.model_copy(update={"value": ValueRange(low=n, high=n, unit="employees")})


def _headcounts(items: list[Evidence], domain: str, company_name: str) -> list[Evidence]:
    """ADR-013, ADR-014, ADR-018. Headcount values that can replace the estimate: official values and LinkedIn
    company-page values. Each is a known minimum: resolve uses the largest.

    Dates do not matter for headcount. A range counts by its lower bound (a known minimum), never by its midpoint.
    ADR-018: a LinkedIn company page whose slug is the domain or the company name is the lead's page, also when the
    model set the scope unknown.
    """
    ok = [e for e in map(_with_count, items)
          if e.evidence_type == EvidenceType.HEADCOUNT
          and e.validation_status == ValidationStatus.VERIFIED
          and effective_scope(e, domain, company_name) == EntityScope.ENTITY
          and e.value is not None
          and e.value.unit.strip().lower() == "employees"
          and HEADCOUNT_WORDS.search(e.excerpt)  # "201 followers" is not a headcount, also in a stored bundle.
          # ADR-020: the number of "fewer than 200 employees" is a maximum, not a minimum. Other counts in the excerpt stay.
          and e.value.low not in {number for number, _ in upper_bounds(e.excerpt)}
          and 0 <= e.value.low <= e.value.high
          and e.value.low == e.value.low.to_integral_value() and e.value.high == e.value.high.to_integral_value()
          and (count_in_excerpt(e.value.low, e.excerpt) and not inside_a_range(e.value.low, e.excerpt)
               if e.value.low == e.value.high else range_in_excerpt(e.value.low, e.value.high, e.excerpt))]
    return [e for e in ok if _headcount_source(e, domain)]


def _headcount_source(e: Evidence, domain: str) -> bool:
    """ADR-015: an official careers page is a job posting by its URL (indirect_proxy), but its count is still official.
    A parked page gives weak_unknown, so it never counts."""
    return (source_type(e.source_url, domain) == SourceType.COMPANY_PAGE
            or e.inference_strength == InferenceStrength.DIRECT and (
                e.reliability == Reliability.DIRECT_PRIMARY
                or e.reliability == Reliability.INDIRECT_PROXY and on_domain(e.source_url, domain)
                and source_type(e.source_url, domain) == SourceType.JOB_POSTING))


def _below_150(items: list[Evidence], domain: str, company_name: str) -> list[tuple[Evidence, Decimal]]:
    """ADR-020: verified headcount items of the company, from a headcount source, whose excerpt sets a maximum below 150
    ("employs fewer than 100 employees", P-025). Dates do not matter for headcount (ADR-013), as for the counts.
    An item that also states 150 or more ("grew from fewer than 100 employees to 700 staff") is not a maximum now.
    shortcut: the past or present of the maximum is not read; other wordings ("a team of under 100") do not match."""
    out = []
    for e in items:
        if (e.evidence_type != EvidenceType.HEADCOUNT or e.validation_status != ValidationStatus.VERIFIED
                or effective_scope(e, domain, company_name) != EntityScope.ENTITY or not _headcount_source(e, domain)):
            continue
        cap, count = excerpt_upper_bound(e.excerpt), excerpt_count(e.excerpt)
        large = (count is not None and count >= TIER_2_EMPLOYEES) or (e.value is not None and e.value.high >= TIER_2_EMPLOYEES)
        if cap is not None and cap < TIER_2_EMPLOYEES and not large:
            out.append((e, cap))
    return out


def _one_side(e: Evidence) -> bool:
    """The whole value is on one side of the employee threshold, so its lower bound decides the criterion."""
    return e.value.low >= TIER_2_EMPLOYEES or e.value.high < TIER_2_EMPLOYEES


def _newest(values: list[Evidence], after: date | None) -> list[Evidence]:
    """A newer dated value supersedes an older one (evidence_resolution.superseded). Ties stay, sorted by ID."""
    values = [e for e in values if after is None or e.published_at is None or e.published_at > after]
    newest = max((e.published_at for e in values), default=None)
    return sorted((e for e in values if e.published_at == newest), key=lambda e: e.evidence_id)


def _superseded(e: Evidence, newer: Evidence | None) -> bool:
    return (newer is not None and newer.evidence_id != e.evidence_id
            and (e.published_at is None or newer.published_at is None or e.published_at < newer.published_at))


def _tiers(gbvs: list, counts: list) -> set[Tier]:
    return {compute_tier(g, c)[0] for g in gbvs for c in counts}


def resolve(lead: NormalizedLead, bundle: EvidenceBundle | None, as_of: datetime, booking_passes: bool = True) -> Resolution:
    """`booking_passes`: False when the evidence gate rejects a booking value. It then cannot hide a conflict (ADR-027)."""
    gbv, employees = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
    if bundle is None:
        return Resolution(gbv, employees)
    estimate_date = lead.lead.estimate_as_of
    all_counts = _headcounts(bundle.evidence, lead.canonical_domain, lead.lead.company_name)
    # Values newer than a dated estimate, and every undated value (ADR-013). Each is a known minimum (ADR-018).
    fresh = [e for e in all_counts if not (e.published_at and estimate_date and e.published_at <= estimate_date)]
    # The largest known minimum wins; ties by ID. A range that spans 150 is R12 only while no count reaches 150.
    one_side = sorted((e for e in fresh if _one_side(e)), key=lambda e: (-e.value.low, e.evidence_id))
    counts = one_side[:1]
    spanning = sorted((e for e in fresh if not _one_side(e)), key=lambda e: (-e.value.high, e.evidence_id))
    bookings = _newest(_values(bundle.evidence, as_of, *_BOOKING), None)
    gbv_options = [e.value.low for e in bookings] or [gbv]
    count_options = [int(e.value.low) for e in counts] or [employees]

    # A. direct_primary. Booking values of the same date that give different full baselines are an unresolved conflict.
    if len(_tiers(gbv_options, count_options)) > 1:
        resolution = Resolution(gbv, employees, conflict_ids=[e.evidence_id for e in bookings], conflict_changes_tier=True)
    else:
        resolution = Resolution(gbv_options[0], count_options[0], bookings[0] if bookings else None,
                                counts[0] if counts else None,
                                employee_range=spanning[0] if spanning and not (
                                    counts and counts[0].value.low >= TIER_2_EMPLOYEES) else None)
    ids = list(resolution.conflict_ids)
    changes = resolution.conflict_changes_tier

    # A value with the same date as a dated estimate does not supersede it. A different tier is a conflict.
    if not counts and estimate_date is not None:
        ties = [e for e in all_counts if e.published_at == estimate_date
                and compute_tier(resolution.gbv, int(e.value.low))[0] != compute_tier(resolution.gbv, employees)[0]]
        ids += [e.evidence_id for e in ties]
        changes = changes or bool(ties)

    # B. Same-class conflicts below direct_primary (evidence_resolution.unresolved). They supersede nothing.
    # A field that a direct_primary value resolved keeps that value; the other field uses this class's values.
    for reliability in (Reliability.CORROBORATED_INDEPENDENT, Reliability.INDIRECT_PROXY):
        g = [] if resolution.gbv_evidence else _newest(_values(bundle.evidence, as_of, *_BOOKING, reliability), None)
        n = [] if resolution.employee_evidence else _newest(
            _values(bundle.evidence, as_of, EvidenceType.HEADCOUNT, "employees", None, reliability), None)
        if len(_tiers([e.value.low for e in g] or [resolution.gbv],
                      [int(e.value.low) for e in n] or [resolution.employees])) > 1:
            ids += [e.evidence_id for e in g + n]
            changes = True

    # C. Material conflicts from research. Operands that are not verified are dropped (docs/architecture.md §9).
    verified = {e.evidence_id: e for e in bundle.evidence if e.validation_status == ValidationStatus.VERIFIED}
    resolver = {EvidenceType.BOOKING_GBV: resolution.gbv_evidence, EvidenceType.HEADCOUNT: resolution.employee_evidence}
    counted = {e.evidence_id for e in fresh}
    for c in bundle.conflicts:
        if c.materiality != ConflictMateriality.MATERIAL or not all(i in verified for i in c.evidence_ids):
            continue
        ops = [verified[i] for i in c.evidence_ids]
        if all(e.evidence_id in counted for e in ops):
            continue  # ADR-018: a disagreement between eligible headcounts is resolved by the largest known minimum.
        if all(_superseded(e, resolver.get(e.evidence_type)) for e in ops):
            continue  # A newer direct_primary value resolved this field (evidence_resolution.superseded).
        ids += c.evidence_ids
        g = [b for e in ops if e.evidence_type == EvidenceType.BOOKING_GBV and e.value for b in (e.value.low, e.value.high)]
        n = [int(b) for e in ops if e.evidence_type == EvidenceType.HEADCOUNT and e.value for b in (e.value.low, e.value.high)]
        changes = changes or len(_tiers(g or [resolution.gbv], n or [resolution.employees])) > 1

    # D. ADR-020: the winning count is 150 or more, but a source of the company says it is below 150. The largest known
    # minimum (ADR-018) cannot resolve a maximum, so this is a conflict that changes the tier (R03), whatever the model's
    # contradictions label says (P-025: LinkedIn 172 and "fewer than 100"; the label changed between runs).
    # Only when the two values give different tiers: with a GBV that sets the tier, the headcount does not matter.
    chosen = resolution.employee_evidence
    if chosen is not None and chosen.value.low >= TIER_2_EMPLOYEES:
        below = _below_150(bundle.evidence, lead.canonical_domain, lead.lead.company_name)
        gbv_used = resolution.gbv if booking_passes else gbv
        if below and len(_tiers([gbv_used], [int(chosen.value.low), int(min(c for _, c in below))])) > 1:
            ids += [chosen.evidence_id] + [e.evidence_id for e, _ in below]
            changes = True
    return replace(resolution, conflict_ids=list(dict.fromkeys(ids)), conflict_changes_tier=changes)


# Stages 2 and 3: tier gate and rules -----------------------------------------


@dataclass(frozen=True)
class Outcome:
    rule_id: str
    reason_codes: list[ReasonCode]
    tier_action: TierAction = TierAction.KEEP
    recommended_tier: Tier | None = None  # None: the baseline.
    potential_tier: Tier | None = None
    priority: FollowUpPriority = FollowUpPriority.LOW
    action: FollowUpAction | None = None  # None: default_follow_up_by_tier.
    evidence_ids: list[str] = field(default_factory=list)


def evidence_gates_pass(a: Assessments | None, headcount: bool = False) -> bool:
    """The shared tier gate (ADR-004) for R04, R05, R11 and P02. The validated value is checked by the caller.
    `headcount`: the move rests on a code-validated headcount only, which passes with each sufficiency label (ADR-027)."""
    sufficiency = _GATE_HEADCOUNT_SUFFICIENCY if headcount else _GATE_SUFFICIENCY
    return (a is not None and a.evidence_sufficiency.label in sufficiency
            and a.contradictions.label in _GATE_CONTRADICTIONS)


def _near_below(lead: NormalizedLead) -> bool:
    gbv, emp = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
    gbv_near = gbv is not None and any(t * _BELOW <= gbv < t for t in (TIER_2_GBV, TIER_1_GBV))
    return gbv_near or (emp is not None and TIER_2_EMPLOYEES * _BELOW_EMP <= emp < TIER_2_EMPLOYEES)


def _near_above(lead: NormalizedLead, tier: Tier) -> bool:
    """M05: the tier rests on one value, and that value is within the band above its threshold."""
    gbv, emp = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
    gbv_met = gbv is not None and gbv >= TIER_2_GBV
    emp_met = emp is not None and emp >= TIER_2_EMPLOYEES
    if tier == Tier.SLG:
        return gbv <= TIER_1_GBV * _ABOVE
    if tier == Tier.PLG_CORE and gbv_met != emp_met:
        return gbv <= TIER_2_GBV * _ABOVE if gbv_met else emp <= TIER_2_EMPLOYEES * _ABOVE
    return False


def _rules(
    lead: NormalizedLead, base: BaselineDecision, res: Resolution, a: Assessments | None, degraded: bool
) -> list[Outcome]:
    """Every rule that matches, in policy order. The first one decides."""
    tier = base.computed_tier
    out: list[Outcome] = []
    if degraded:
        out.append(Outcome("R01_DEGRADED", [ReasonCode.PROVIDER_UNAVAILABLE], action=FollowUpAction.RESEARCH_REVIEW))
    if lead.entity_match != EntityMatch.CONFIRMED:
        out.append(Outcome("R02_ENTITY_UNCERTAIN", [ReasonCode.ENTITY_UNCERTAIN],
                           priority=FollowUpPriority.MEDIUM, action=FollowUpAction.RESEARCH_REVIEW))
    if res.conflict_ids:
        action = TierAction.REVIEW if res.conflict_changes_tier else TierAction.KEEP  # Keep: the tier is the same.
        out.append(Outcome("R03_MATERIAL_CONFLICT", [ReasonCode.CONFLICTING_EVIDENCE], action,
                           priority=FollowUpPriority.MEDIUM, action=FollowUpAction.AE_REVIEW,
                           evidence_ids=res.conflict_ids))

    # A booking value needs the full gate; a headcount needs only the contradictions gate (ADR-027). A value that fails its
    # gate supersedes nothing here, so the recomputed tier uses the lead's own value for that field.
    gbv_ev = res.gbv_evidence if evidence_gates_pass(a) else None
    emp_ev = res.employee_evidence if evidence_gates_pass(a, headcount=True) else None
    if gbv_ev or emp_ev:
        entered_gbv, estimate = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
        gbv_used = res.gbv if gbv_ev else entered_gbv
        employees_used = res.employees if emp_ev else estimate
        recomputed = compute_tier(gbv_used, employees_used)[0]
        if gbv_ev and compute_tier(gbv_used, estimate)[0] < tier:
            out.append(Outcome("R04_QUALIFIED_GBV_CROSSING", [ReasonCode.QUALIFIED_GBV_CROSSING], TierAction.UPGRADE,
                               recomputed, priority=FollowUpPriority.HIGH, action=FollowUpAction.AE_REVIEW,
                               evidence_ids=[gbv_ev.evidence_id]))
        if emp_ev and compute_tier(entered_gbv, employees_used)[0] < tier:
            out.append(Outcome("R05_HEADCOUNT_CROSSING", [ReasonCode.HEADCOUNT_CROSSING], TierAction.UPGRADE,
                               recomputed, priority=FollowUpPriority.HIGH, action=FollowUpAction.AE_REVIEW,
                               evidence_ids=[emp_ev.evidence_id]))
        if recomputed > tier:  # Never downgrade at the initial decision.
            ids = [e.evidence_id for e in (gbv_ev, emp_ev) if e]
            out.append(Outcome("R11_QUALIFIED_DOWNWARD_CROSSING", [ReasonCode.QUALIFIED_DOWNWARD_CROSSING],
                               TierAction.REVIEW, priority=FollowUpPriority.MEDIUM,
                               action=FollowUpAction.AE_REVIEW, evidence_ids=ids))

    if a is not None:
        r = res.employee_range
        if r and tier != Tier.SLG and compute_tier(res.gbv, int(r.value.high))[0] < tier:
            out.append(Outcome("R12_HEADCOUNT_RANGE_SPANS", [ReasonCode.HEADCOUNT_RANGE_SPANS_THRESHOLD],
                               potential_tier=Tier(tier - 1), priority=FollowUpPriority.MEDIUM,
                               action=FollowUpAction.SALES_QUALIFICATION, evidence_ids=[r.evidence_id]))
        growing = a.growth.label in (Growth.GROWING, Growth.RAPIDLY_GROWING)
        high_travel = a.travel_intensity.label == TravelIntensity.HIGH
        if tier != Tier.SLG and (growing or high_travel):
            high = _near_below(lead) or (a.growth.label == Growth.RAPIDLY_GROWING and high_travel)
            ids = (a.growth.evidence_ids if growing else []) + (a.travel_intensity.evidence_ids if high_travel else [])
            out.append(Outcome("R06_QUALIFY_GROWTH", [ReasonCode.QUALIFY_GROWTH], potential_tier=Tier(tier - 1),
                               priority=FollowUpPriority.HIGH if high else FollowUpPriority.MEDIUM,
                               action=FollowUpAction.SALES_QUALIFICATION, evidence_ids=ids))
        if tier == Tier.GROWTH and a.support_complexity.label == SupportComplexity.HIGH:
            out.append(Outcome("R07_HIGH_SUPPORT_NEED", [ReasonCode.HIGH_SUPPORT_NEED],
                               priority=FollowUpPriority.MEDIUM, action=FollowUpAction.ONBOARDING_ASSIST,
                               evidence_ids=a.support_complexity.evidence_ids))

    gbv, emp = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
    if tier == Tier.PLG_CORE and gbv is not None and gbv < TIER_2_GBV and emp is not None and emp >= TIER_2_EMPLOYEES:
        out.append(Outcome("R08_EMPLOYEE_CRITERION_ONLY", [ReasonCode.EMPLOYEE_CRITERION_ONLY],
                           action=FollowUpAction.ONBOARDING_ASSIST))
    insufficient = a is not None and a.evidence_sufficiency.label == EvidenceSufficiency.INSUFFICIENT
    if base.provisional or insufficient:
        missing = [c for c in base.reason_codes if c in (ReasonCode.MISSING_GBV, ReasonCode.MISSING_HEADCOUNT)]
        out.append(Outcome("R09_MISSING_DATA", missing, action=FollowUpAction.RESEARCH_REVIEW))
    if not out:
        # ADR-023: unknown growth is not "no growth". Tier 1 cannot go higher, so it needs no note (as R06).
        unknown = a is not None and a.growth.label == Growth.UNKNOWN and tier != Tier.SLG
        out.append(Outcome("R10_BASELINE_SUPPORTED", [ReasonCode.GROWTH_UNKNOWN] if unknown else []))
    return sorted(out, key=lambda o: INITIAL_RULE_ORDER.index(o.rule_id))


# Stage 4: modifiers and derived fields ---------------------------------------


def _stale(bundle: EvidenceBundle | None, material: set[str], as_of: datetime) -> list[str]:
    """M02: the stale material items. Material evidence: what the classifier cited and what the rules used.
    Freshness is recomputed at as_of."""
    if bundle is None:
        return []
    return [e.evidence_id for e in bundle.evidence if e.evidence_id in material
            and e.evidence_type != EvidenceType.HEADCOUNT  # ADR-013: dates do not matter for headcount.
            and (e.freshness == Freshness.STALE or freshness(e.evidence_type, e.published_at, as_of) == Freshness.STALE)]


def _review_triggers(tier: Tier) -> list[str]:
    triggers = []
    if tier == Tier.GROWTH:
        triggers += [f"A verified employee count of {TIER_2_EMPLOYEES} or more",
                     f"A verified annual GBV of {TIER_2_GBV:.0f} USD or more"]
    if tier != Tier.SLG:
        triggers.append(f"A verified annual GBV of {TIER_1_GBV:.0f} USD or more")
    return triggers


def decide(
    lead: NormalizedLead,
    base: BaselineDecision,
    bundle: EvidenceBundle | None,
    result: ClassificationResult | None,
    rubrics: RubricSet,
    decided_at: datetime,
) -> RoutingDecision:
    """Version 1 of the decision. `result` is the authoritative provider's result (Bedrock in shadow mode)."""
    if base != baseline(lead.lead):
        raise ValueError("baseline does not belong to this lead")
    degraded = (result is None or bundle is None or result.status != ClassificationStatus.OK
                or bundle.as_of > decided_at  # Evidence from after the decision is not known at the decision.
                or bool(result_problems(result, lead, bundle, rubrics)))
    a = None if degraded else result.assessments
    res = resolve(lead, bundle if not degraded else None, decided_at, evidence_gates_pass(a))
    matched = _rules(lead, base, res, a, degraded)
    first = matched[0]

    rule_ids = [o.rule_id for o in matched]
    codes = list(base.reason_codes) + [c for o in matched for c in o.reason_codes]
    priority = first.priority
    if _near_below(lead):
        rule_ids.append("M01_NEAR_THRESHOLD")
        codes.append(ReasonCode.NEAR_THRESHOLD)
        if a is not None and (a.travel_intensity.label == TravelIntensity.HIGH or a.growth.label == Growth.RAPIDLY_GROWING):
            priority = _PRIORITY[min(_PRIORITY.index(priority) + 1, len(_PRIORITY) - 1)]
    supersession = [e.evidence_id for e in (res.gbv_evidence, res.employee_evidence) if e]
    used = [i for o in matched for i in o.evidence_ids] + supersession
    stale = _stale(bundle, set(used) | set(a.cited_ids() if a else []), decided_at)
    if stale:
        rule_ids.append("M02_STALE_EVIDENCE")
        codes.append(ReasonCode.STALE_EVIDENCE)
    if base.tier_discrepancy:
        rule_ids.append("M03_TIER_DISCREPANCY")
    if _near_above(lead, base.computed_tier):
        rule_ids.append("M05_NEAR_ABOVE_THRESHOLD")
        codes.append(ReasonCode.NEAR_THRESHOLD_ABOVE)
    codes = list(dict.fromkeys(codes))

    insufficient = a is not None and a.evidence_sufficiency.label == EvidenceSufficiency.INSUFFICIENT
    provisional = base.provisional or insufficient or bool(stale) or degraded or bool(res.conflict_ids) \
        or lead.entity_match != EntityMatch.CONFIRMED  # Derived after the rules: a rule cannot clear it.

    ids = {o.rule_id for o in matched}
    if degraded:
        risk = MisalignmentRisk.UNKNOWN
    elif ids & {"R03_MATERIAL_CONFLICT", "R04_QUALIFIED_GBV_CROSSING", "R05_HEADCOUNT_CROSSING",
                "R11_QUALIFIED_DOWNWARD_CROSSING"}:
        risk = MisalignmentRisk.LIKELY
    elif ids & {"R02_ENTITY_UNCERTAIN", "R12_HEADCOUNT_RANGE_SPANS", "R06_QUALIFY_GROWTH", "R07_HIGH_SUPPORT_NEED", "R08_EMPLOYEE_CRITERION_ONLY"} \
            or {ReasonCode.NEAR_THRESHOLD, ReasonCode.NEAR_THRESHOLD_ABOVE, ReasonCode.TIER_DISCREPANCY} & set(codes):
        risk = MisalignmentRisk.POSSIBLE
    elif "R09_MISSING_DATA" in ids or ReasonCode.GROWTH_UNKNOWN in codes:
        risk = MisalignmentRisk.UNKNOWN
    else:
        risk = MisalignmentRisk.UNLIKELY

    recommended = first.recommended_tier or base.computed_tier
    verified = {e.evidence_id for e in bundle.evidence if e.validation_status == ValidationStatus.VERIFIED} \
        if bundle is not None else set()
    uncertainties = [_UNCERTAINTY_TEXT[c] for c in codes if c in _UNCERTAINTY_TEXT]
    if insufficient:
        uncertainties.append("The classifier judged the evidence insufficient.")
    return RoutingDecision(
        decision_id=f"decision-{lead.lead.event_id}-v1",
        version=1,
        event_id=lead.lead.event_id,
        company_id=lead.canonical_company_id,
        baseline_tier=base.computed_tier,
        prior_approved_tier=None,
        recommended_tier=recommended,
        potential_tier=first.potential_tier,
        tier_action=first.tier_action,
        follow_up_priority=priority,
        follow_up_action=first.action or _DEFAULT_FOLLOW_UP[recommended],
        misalignment_risk=risk,
        supporting_evidence_ids=list(dict.fromkeys(i for i in used if i in verified)),
        rule_evidence={rid: list(dict.fromkeys(i for i in ids if i in verified)) for rid, ids in
                       [(o.rule_id, o.evidence_ids) for o in matched] + [("M02_STALE_EVIDENCE", stale)] if ids},
        uncertainties=uncertainties,
        reason_codes=codes,
        rule_ids=rule_ids,
        provisional=provisional,
        review_triggers=_review_triggers(recommended),
        needs_human_approval=first.tier_action != TierAction.KEEP,
        previous_decision_id=None,
        authoritative_provider=None if degraded else result.provider,
        status=StageStatus.DEGRADED if degraded else StageStatus.OK,
        policy_version=POLICY_VERSION,
        decided_at=decided_at,
        last_tier_change_at=decided_at if first.tier_action == TierAction.UPGRADE else None,
    )
