"""Post-signup revision (MASTER_PLAN §10, policies/routing_policy.yaml `revision_rules`).

The revision compares the post-signup record with the frozen prior decision, never with the supplied tier.
The first revision rule that matches decides. PM01 then adds its reason code. A revision never changes
the tier from activity counts: only P02 (monetary booking GBV with known coverage) can, through the shared gate.
"""

from datetime import datetime, timedelta
from decimal import Decimal

from navan_growth.domain.enums import (
    FollowUpAction,
    FollowUpPriority,
    MisalignmentRisk,
    ReasonCode,
    RevisionAction,
    Tier,
    TierAction,
)
from navan_growth.domain.schemas import Assessments, DecisionRevision, PostSignupEvent, RoutingDecision
from navan_growth.routing.baseline import POLICY, POLICY_VERSION, compute_tier
from navan_growth.routing.decision_engine import evidence_gates_pass

_p = POLICY["revision_parameters"]
MIN_BOOKINGS: int = _p["min_bookings"]
MIN_TRAVELERS: int = _p["min_travelers"]
DECLINE_PCT = Decimal(_p["decline_pct"])
GROWTH_PCT = Decimal(_p["growth_pct"])
COOLDOWN = timedelta(days=_p["cooldown_days_between_tier_changes"])
_DEFAULT_FOLLOW_UP = {Tier(k): FollowUpAction(v) for k, v in POLICY["default_follow_up_by_tier"].items()}
CHECKPOINT_DAYS = (7, 30, 60, 90)  # Proposed checkpoints after signup (MASTER_PLAN §10), not Navan policy.
REVISION_RULE_ORDER = [r["id"] for r in POLICY["revision_rules"]]  # The YAML list order is the precedence.
assert REVISION_RULE_ORDER[0] == "P01_NO_ACTIVITY_RECORD" and REVISION_RULE_ORDER[-1] == "P06_CONFIRM", \
    "P01 must be first (no record) and P06 last (fallback)"
_COMPARED = ("recommended_tier", "potential_tier", "tier_action", "follow_up_priority", "follow_up_action",
             "needs_human_approval", "review_triggers")


def reassess(
    prior: RoutingDecision,
    post: PostSignupEvent | None,
    employees: int | None,
    assessments: Assessments | None,
    revised_at: datetime,
    signup_at: datetime,
) -> DecisionRevision:
    """`employees` is the count the prior decision used (the estimate or the superseding verified value).
    `assessments` is the prior authoritative classifier result, for the shared evidence gate in P02.
    `signup_at` anchors the checkpoints (the lead's submitted_at in the exercise).
    """
    if revised_at < prior.decided_at:
        raise ValueError("revision is out of order with the prior decision")
    if post is not None:
        if post.company_id != prior.company_id:
            raise ValueError("post-signup record is for a different company")
        if not prior.decided_at <= post.observed_at <= revised_at:
            raise ValueError("post-signup record is out of order with the prior decision")
    # shortcut: no approval store in the PoC, so the prior recommendation counts as approved; add one with CRM review.
    approved = prior.recommended_tier
    common = dict(revision_id=f"revision-{prior.decision_id}-v{prior.version + 1}",
                  previous_decision_id=prior.decision_id, previous_version=prior.version,
                  policy_version=POLICY_VERSION, revised_at=revised_at)
    if post is None:  # Missing is not zero: no record is not a record of zero activity.
        return DecisionRevision(post_signup_event_id=None, action=RevisionAction.NONE, new_decision=None,
                                changed_fields=[], follow_up_changed=False, reason_codes=[],
                                rule_ids=["P01_NO_ACTIVITY_RECORD"], next_review_at=None, **common)

    # Defaults: confirm, nothing changes.
    action, codes = RevisionAction.CONFIRM, []
    tier, tier_action, potential = approved, TierAction.KEEP, prior.potential_tier
    priority, follow_up = prior.follow_up_priority, prior.follow_up_action
    approval, risk = False, prior.misalignment_risk
    if potential is not None and potential >= tier:
        potential = None

    sample_known = post.bookings is not None and post.travelers is not None
    # Each known count counts on its own; an unknown count stays unknown.
    low_sample = ((post.bookings is not None and post.bookings < MIN_BOOKINGS)
                  or (post.travelers is not None and post.travelers < MIN_TRAVELERS))
    growth = post.growth_pct
    recomputed = None
    if post.booking_gbv_usd is not None and post.coverage_days:
        annual = post.booking_gbv_usd * Decimal(365) / Decimal(post.coverage_days)
        recomputed = compute_tier(annual, employees)[0]  # Not rounded: rounding can cross a threshold.

    # Each condition stands alone (the YAML states P07's sample and growth conditions); the YAML order picks one.
    sample_passes = sample_known and not low_sample
    matched = {
        "P02_QUALIFIED_GBV_CROSSING": recomputed is not None and recomputed != approved,
        "P03_LOW_SAMPLE": low_sample,
        "P04_ADOPTION_DECLINE": growth is not None and growth <= DECLINE_PCT,
        "P07_ADOPTION_NEAR_THRESHOLD": ReasonCode.NEAR_THRESHOLD in prior.reason_codes and sample_passes
        and growth is not None and growth > DECLINE_PCT,
        "P05_ADOPTION_GROWTH": growth is not None and growth >= GROWTH_PCT,
        "P06_CONFIRM": True,
    }
    rule = next(r for r in REVISION_RULE_ORDER if matched.get(r))
    if rule == "P02_QUALIFIED_GBV_CROSSING":
        codes = [ReasonCode.QUALIFIED_GBV_CROSSING]
        priority, follow_up, approval, risk = FollowUpPriority.HIGH, FollowUpAction.AE_REVIEW, True, MisalignmentRisk.LIKELY
        last = prior.last_tier_change_at
        cooled = last is None or revised_at - last >= COOLDOWN
        if evidence_gates_pass(assessments) and cooled:
            if recomputed < approved:
                action, tier, tier_action = RevisionAction.UPGRADE, recomputed, TierAction.UPGRADE
            else:
                action, tier_action = RevisionAction.REVIEW, TierAction.REVIEW
            potential = None
        else:
            action, approval = RevisionAction.INVESTIGATE, False
    elif rule == "P03_LOW_SAMPLE":
        codes = [ReasonCode.LOW_SAMPLE]
    elif rule == "P04_ADOPTION_DECLINE":  # Never downgrade from activity alone.
        action, codes = RevisionAction.INVESTIGATE, [ReasonCode.ADOPTION_DECLINE]
        priority, follow_up, risk = FollowUpPriority.MEDIUM, FollowUpAction.ONBOARDING_ASSIST, MisalignmentRisk.POSSIBLE
    elif rule == "P07_ADOPTION_NEAR_THRESHOLD":
        codes = [ReasonCode.ADOPTION_NEAR_THRESHOLD]
        priority, follow_up, potential, risk = _qualify(tier, FollowUpPriority.HIGH, prior)
    elif rule == "P05_ADOPTION_GROWTH":
        codes = [ReasonCode.ADOPTION_GROWTH]
        priority, follow_up, potential, risk = _qualify(tier, FollowUpPriority.MEDIUM, prior)

    rule_ids, triggers = [rule], list(prior.review_triggers)
    if post.travelers is not None and employees is not None and post.travelers >= employees:
        rule_ids.append("PM01_TRAVELERS_AT_OR_ABOVE_HEADCOUNT")
        codes.append(ReasonCode.HEADCOUNT_ESTIMATE_STALE)
        triggers.append("Refresh the employee count: travelers in the window reached the estimate")

    candidate = dict(recommended_tier=tier, potential_tier=potential, tier_action=tier_action,
                     follow_up_priority=priority, follow_up_action=follow_up, needs_human_approval=approval,
                     review_triggers=list(dict.fromkeys(triggers)))
    changed = [f for f in _COMPARED if candidate[f] != getattr(prior, f)]
    if not changed and action in (RevisionAction.UPGRADE, RevisionAction.REVIEW):
        action = RevisionAction.CONFIRM  # The same open recommendation again: nothing new to approve.
    new = None
    if changed:
        new = RoutingDecision(
            **(prior.model_dump(exclude=set(_COMPARED)) | candidate | dict(
                version=prior.version + 1,
                event_id=post.event_id,
                prior_approved_tier=approved,
                misalignment_risk=risk,
                reason_codes=list(dict.fromkeys(prior.reason_codes + codes)),
                rule_ids=rule_ids,
                rule_evidence={},  # ADR-021: the initial rules no longer matched; a revision records no per-rule items.
                previous_decision_id=prior.decision_id,
                policy_version=POLICY_VERSION,
                decided_at=revised_at,
                last_tier_change_at=revised_at if tier_action in (TierAction.UPGRADE, TierAction.DOWNGRADE)
                else prior.last_tier_change_at,
            )))
    return DecisionRevision(
        post_signup_event_id=post.event_id, action=action, new_decision=new, changed_fields=changed,
        follow_up_changed=bool({"follow_up_action", "follow_up_priority"} & set(changed)),
        reason_codes=codes, rule_ids=rule_ids, new_evidence_ids=[post.event_id],
        next_review_at=_next_checkpoint(post, signup_at), **common)


def _next_checkpoint(post: PostSignupEvent, signup_at: datetime) -> datetime | None:
    """The first proposed checkpoint after this observation, counted from signup. None after the last one."""
    due = (signup_at + timedelta(days=d) for d in CHECKPOINT_DAYS)
    return next((t for t in due if t > post.observed_at), None)


def _qualify(tier: Tier, priority: FollowUpPriority, prior: RoutingDecision):
    """P05 and P07: keep the tier, qualify one tier up. Tier 1 gets its default follow-up only (tier_1_override)."""
    if tier == Tier.SLG:
        return prior.follow_up_priority, _DEFAULT_FOLLOW_UP[tier], None, prior.misalignment_risk
    return priority, FollowUpAction.SALES_QUALIFICATION, Tier(tier - 1), MisalignmentRisk.POSSIBLE
