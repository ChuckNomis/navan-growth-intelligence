"""The evidence summary (ADR-013): for each evidence item, what it found, its source, which classifier label cited
it, if the decision used it, and if it can change the tier, with the code's reason. Deterministic: no model writes it.
"""

from datetime import datetime

from navan_growth.domain.enums import EvidenceType, ValidationStatus
from navan_growth.domain.schemas import (
    Assessments, ClassificationResult, Evidence, EvidenceBundle, NormalizedLead, RoutingDecision,
)

from .baseline import TIER_2_EMPLOYEES, compute_tier
from .decision_engine import _BOOKING, _headcounts, _one_side, _values


def _move(lead: NormalizedLead, new: int, what: str) -> str:
    old = compute_tier(lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count)[0]
    if new < old:
        return f"yes: {what} (Tier {old} to Tier {new}; needs human approval and the evidence gates)"
    if new > old:
        return f"review: {what} gives Tier {new} below Tier {old} (R11; never a downgrade at the initial decision)"
    return f"no: {what}; the tier stays Tier {old}"


def tier_effect(e: Evidence, lead: NormalizedLead, as_of: datetime) -> str:
    """Can this item alone change the tier? The same checks as decision_engine.resolve, item by item.
    A conflict with another item, an official value that wins, or a failed gate can still stop it."""
    if e.validation_status != ValidationStatus.VERIFIED:
        return f"no: {e.validation_status.value}, not verified"
    gbv, emp = lead.lead.entered_gbv_usd, lead.lead.estimated_employee_count
    if e.evidence_type == EvidenceType.HEADCOUNT:
        found = _headcounts([e], lead.canonical_domain, lead.lead.company_name)
        if not found:
            return ("no: not an official count, or a LinkedIn company-page count or range, with its number in the excerpt"
                    " and entity scope")
        e = found[0]  # ADR-018: it can have the count read from its excerpt.
        estimate_date = lead.lead.estimate_as_of
        if e.published_at and estimate_date and e.published_at <= estimate_date:
            return f"no: published {e.published_at}, not newer than the dated estimate of {estimate_date}"
        low, high = int(e.value.low), int(e.value.high)
        if not _one_side(e):
            return f"no: the range {low}-{high} spans {TIER_2_EMPLOYEES}; a recommendation only (R12)"
        what = f"count {low}" if low == high else f"lower bound {low} of {low}-{high}"
        what += f" {'>=' if low >= TIER_2_EMPLOYEES else '<'} {TIER_2_EMPLOYEES}"
        return _move(lead, compute_tier(gbv, low)[0], what) + " (the largest known minimum wins, ADR-018)"
    if e.evidence_type == EvidenceType.BOOKING_GBV:
        if not _values([e], as_of, *_BOOKING):
            return "no: not a verified, dated, current, official annual USD booking value"
        return _move(lead, compute_tier(e.value.low, emp)[0], f"annual booking value {e.value.low:,.0f} USD")
    return f"no: {e.evidence_type.value} is not a tier input (only headcount and annual booking GBV are)"


def evidence_summary(lead: NormalizedLead, bundle: EvidenceBundle, results: list[ClassificationResult],
                     decision: RoutingDecision) -> list[dict]:
    rows = []
    for e in bundle.evidence:
        cited = [f"{r.provider.value} {dim}: {getattr(r.assessments, dim).label}" for r in results if r.assessments
                 for dim in Assessments.model_fields if e.evidence_id in getattr(r.assessments, dim).evidence_ids]
        rows.append({
            "evidence_id": e.evidence_id, "evidence_type": e.evidence_type.value, "found": e.observation,
            "value": None if e.value is None else f"{e.value.low}-{e.value.high} {e.value.unit}"
            if e.value.low != e.value.high else f"{e.value.low} {e.value.unit}",
            "source_url": e.source_url, "reliability": e.reliability.value, "validation_status": e.validation_status.value,
            "cited_by": cited or ["not cited"],
            "used_by_decision": e.evidence_id in decision.supporting_evidence_ids,
            "can_change_tier": tier_effect(e, lead, decision.decided_at)})
    return rows
