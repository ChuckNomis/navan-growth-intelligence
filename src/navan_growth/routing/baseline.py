"""The §1.1 baseline tier (MASTER_PLAN §1.1, policies/routing_policy.yaml `baseline`).

Exact boundaries, Tier 1 first. A missing value is unknown, not zero, and makes the result provisional
when the value could give a higher tier. The supplied tier is kept separate and never overwritten.
"""

from decimal import Decimal
from pathlib import Path

import yaml

from navan_growth.domain.enums import ReasonCode, Tier
from navan_growth.domain.schemas import BaselineDecision, LeadSubmitEvent

# shortcut: reads the policy from the repository tree; Phase 4 Lambda packaging must ship policies/ or set this path.
POLICY_PATH = Path(__file__).resolve().parents[3] / "policies" / "routing_policy.yaml"
POLICY: dict = yaml.safe_load(POLICY_PATH.read_text(encoding="utf-8"))
POLICY_VERSION: str = POLICY["version"]
_b = POLICY["baseline"]
TIER_1_GBV = Decimal(_b["tier_1"]["gbv_usd_min"])
TIER_2_GBV = Decimal(_b["tier_2"]["gbv_usd_min"])
TIER_2_EMPLOYEES: int = _b["tier_2"]["or_employees_min"]


def compute_tier(gbv: Decimal | None, employees: int | None) -> tuple[Tier, bool]:
    """Return (tier, provisional)."""
    if gbv is not None and gbv >= TIER_1_GBV:
        return Tier.SLG, False
    if (gbv is not None and gbv >= TIER_2_GBV) or (employees is not None and employees >= TIER_2_EMPLOYEES):
        return Tier.PLG_CORE, gbv is None  # A missing GBV could still give Tier 1.
    return Tier.GROWTH, gbv is None or employees is None


def baseline(lead: LeadSubmitEvent) -> BaselineDecision:
    gbv, employees = lead.entered_gbv_usd, lead.estimated_employee_count
    tier, provisional = compute_tier(gbv, employees)
    codes = []
    if gbv is None:
        codes.append(ReasonCode.MISSING_GBV)
    if employees is None:
        codes.append(ReasonCode.MISSING_HEADCOUNT)
    discrepancy = lead.supplied_tier is not None and lead.supplied_tier != tier
    if discrepancy:
        codes.append(ReasonCode.TIER_DISCREPANCY)
    return BaselineDecision(
        computed_tier=tier,
        provisional=provisional,
        reason_codes=codes,
        supplied_tier=lead.supplied_tier,
        tier_discrepancy=discrepancy,
        policy_version=POLICY_VERSION,
    )
