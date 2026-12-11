"""Domain contracts (MASTER_PLAN §7).

All models are frozen and strict, and reject unknown fields. Money is Decimal.
Timestamps must be timezone-aware UTC. A missing value is None, never 0.
Model output is untrusted even when it passes these schemas: the excerpt and
evidence ID checks against the bundle are separate (`EvidenceBundle.unknown_ids`).
`frozen=True` stops field assignment, but nested lists and dicts can still change.
Call `EvidenceBundle.verify_sha256()` before a stage reads a bundle.
"""

import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Generic, Self, TypeVar

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .enums import (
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
    GbvBand,
    Growth,
    InferenceStrength,
    MisalignmentRisk,
    Provider,
    ProviderMode,
    ReasonCode,
    Reliability,
    ResearchCompleteness,
    ResearchMode,
    RetrievalStatus,
    RevisionAction,
    SourceType,
    StageStatus,
    SupportComplexity,
    Tier,
    TierAction,
    TravelIntensity,
    ValidationStatus,
)

SCHEMA_VERSION = "1.0"


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be UTC")
    return value


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_require_utc)]
UsdAmount = Annotated[Decimal, Field(ge=0, decimal_places=2)]
Count = Annotated[int, Field(ge=0)]
NonEmptyStr = Annotated[str, Field(min_length=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
# A label cannot start or end with a hyphen (RFC 1123). No lookarounds: Pydantic uses the Rust regex engine.
Domain = Annotated[str, Field(max_length=253, pattern=r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ModelOutputModel(BaseModel):
    """For contracts that a model fills (MASTER_PLAN §7: strict JSON vs Python validation).

    Strands builds structured output with `Model(**tool_input)`, which is Python-mode validation.
    Strict Python mode refuses "high" for an enum and 3 for a Decimal, so the model retries forever.
    Lax mode only converts types. Unknown fields and labels outside the enums still fail.
    """

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)


def canonical_sha256(model: BaseModel, exclude: set[str] | None = None) -> str:
    """SHA-256 of sorted-key compact JSON. Exclude the field that holds the digest itself."""
    payload = model.model_dump(mode="json", exclude=exclude)
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unique(items: list, name: str) -> None:
    if len(items) != len(set(items)):
        raise ValueError(f"{name} has duplicates")


# Ingestion ---------------------------------------------------------------


class LeadSubmitEvent(StrictModel):
    """The lead at the lead_submit moment. It has no post-signup field, and extra='forbid' rejects one."""

    event_id: NonEmptyStr
    scenario_id: NonEmptyStr  # Exercise scenario key, not a production event ID.
    company_name: NonEmptyStr
    company_domain: Domain
    submitted_at: UtcDatetime  # Simulated for the exercise. The CSV has no timestamps.
    as_of: UtcDatetime
    entered_gbv_usd: UsdAmount | None
    estimated_employee_count: Count | None
    estimate_as_of: date | None  # Unknown for the supplied enrichment estimate.
    supplied_tier: Tier | None
    source: NonEmptyStr
    schema_version: str = SCHEMA_VERSION

    @model_validator(mode="after")
    def _no_future_dates(self) -> Self:
        if self.submitted_at > self.as_of:
            raise ValueError("submitted_at is after as_of")
        if self.estimate_as_of is not None and self.estimate_as_of > self.as_of.date():
            raise ValueError("estimate_as_of is after as_of")
        return self


class NormalizedLead(StrictModel):
    canonical_company_id: NonEmptyStr
    canonical_domain: Domain
    entity_match: EntityMatch
    lead: LeadSubmitEvent
    validation_flags: list[str] = Field(default_factory=list)
    provenance: NonEmptyStr


class BaselineDecision(StrictModel):
    computed_tier: Tier
    provisional: bool
    reason_codes: list[ReasonCode]
    supplied_tier: Tier | None
    tier_discrepancy: bool
    policy_version: NonEmptyStr

    @model_validator(mode="after")
    def _discrepancy_matches(self) -> Self:
        expected = self.supplied_tier is not None and self.supplied_tier != self.computed_tier
        if self.tier_discrepancy != expected:
            raise ValueError("tier_discrepancy must equal (supplied_tier differs from computed_tier)")
        if self.tier_discrepancy != (ReasonCode.TIER_DISCREPANCY in self.reason_codes):
            raise ValueError("TIER_DISCREPANCY reason code must match tier_discrepancy")
        return self


# Research and evidence ---------------------------------------------------


class SourceDocument(StrictModel):
    source_id: NonEmptyStr
    url: Annotated[str, Field(pattern=r"^https://")]
    title: str | None
    source_type: SourceType
    publisher: str | None
    retrieved_at: UtcDatetime
    published_at: date | None  # Unknown date gives unknown freshness.
    scope: EntityScope
    content_sha256: Sha256 | None
    artifact_ref: str | None
    retrieval_status: RetrievalStatus

    @model_validator(mode="after")
    def _content_when_ok(self) -> Self:
        if self.retrieval_status == RetrievalStatus.OK and self.content_sha256 is None:
            raise ValueError("a retrieved document needs content_sha256")
        return self


class ValueRange(ModelOutputModel):
    """A typed value. A single value has low == high. Keep a range; do not use its midpoint as a count."""

    low: Decimal
    high: Decimal
    unit: NonEmptyStr  # For example "employees", "USD", "offices".
    period: str | None = None  # For example "FY2025" or "annual".

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.low > self.high:
            raise ValueError("low must be <= high")
        return self


class ExtractedObservation(ModelOutputModel):
    """Model output. It has no URL or retrieval date: the code takes those from SourceDocument."""

    source_id: NonEmptyStr
    evidence_type: EvidenceType
    observation: NonEmptyStr
    supporting_excerpt: NonEmptyStr
    value: ValueRange | None = None
    scope: EntityScope


class ExtractionResult(ModelOutputModel):
    observations: list[ExtractedObservation]
    missing_information: list[str] = Field(default_factory=list)
    possible_conflicts: list[str] = Field(default_factory=list)


class Evidence(StrictModel):
    evidence_id: NonEmptyStr
    source_id: NonEmptyStr
    source_url: Annotated[str, Field(pattern=r"^https://")]
    evidence_type: EvidenceType
    observation: NonEmptyStr
    excerpt: NonEmptyStr
    value: ValueRange | None
    scope: EntityScope
    retrieved_at: UtcDatetime
    published_at: date | None
    reliability: Reliability
    freshness: Freshness
    inference_strength: InferenceStrength
    validation_status: ValidationStatus

    @model_validator(mode="after")
    def _unknown_date_is_not_current(self) -> Self:
        if self.published_at is None and self.freshness == Freshness.CURRENT:
            raise ValueError("an unknown publication date cannot be current")
        if self.published_at is not None and self.published_at > self.retrieved_at.date():
            raise ValueError("published_at is after retrieved_at")
        return self


class Conflict(StrictModel):
    """Both items stay in the bundle. No silent averaging."""

    evidence_ids: Annotated[list[str], Field(min_length=2)]
    field: NonEmptyStr
    materiality: ConflictMateriality
    reason: NonEmptyStr  # Scope or date reason.


class EvidenceBundle(StrictModel):
    """Frozen after research. Both classifiers get the same bundle."""

    bundle_id: NonEmptyStr
    bundle_sha256: Sha256
    company_id: NonEmptyStr
    as_of: UtcDatetime
    evidence: list[Evidence]
    missing_fields: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    research_completeness: ResearchCompleteness
    provenance: NonEmptyStr
    research_trace_ref: str | None

    @model_validator(mode="after")
    def _references(self) -> Self:
        _unique([e.evidence_id for e in self.evidence], "evidence_id")
        for c in self.conflicts:
            if missing := self.unknown_ids(c.evidence_ids):
                raise ValueError(f"conflict refers to unknown evidence IDs: {sorted(missing)}")
        if any(e.retrieved_at > self.as_of for e in self.evidence):
            raise ValueError("evidence retrieved after the bundle as_of")
        self.verify_sha256()
        return self

    def compute_sha256(self) -> str:
        return canonical_sha256(self, exclude={"bundle_sha256"})

    def verify_sha256(self) -> None:
        """Raise if the content changed after the digest was set (nested lists can change)."""
        if self.compute_sha256() != self.bundle_sha256:
            raise ValueError("bundle_sha256 does not match the bundle content")

    def unknown_ids(self, ids: list[str]) -> set[str]:
        return set(ids) - {e.evidence_id for e in self.evidence}


# Classification ----------------------------------------------------------

LabelT = TypeVar("LabelT")


class DimensionAssessment(ModelOutputModel, Generic[LabelT]):
    label: LabelT
    evidence_ids: list[str] = Field(default_factory=list)
    # Strict numbers: lax mode would turn True into 1.0 and invent certainty.
    provider_confidence: Annotated[float, Field(ge=0, le=1, strict=True)] | None = None  # Provider output, not calibrated.
    probabilities: dict[LabelT, Annotated[float, Field(ge=0, le=1, strict=True)]] | None = None
    uncertainty: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _probabilities(self) -> Self:
        if self.probabilities is not None:
            if abs(sum(self.probabilities.values()) - 1) > 1e-3:
                raise ValueError("probabilities must sum to one")
            if self.label not in self.probabilities:
                raise ValueError("probabilities must include the selected label")
        return self


class Assessments(ModelOutputModel):
    """One answer per rubric question (rubrics/*.yaml, applies_to: classifier)."""

    gbv_band: DimensionAssessment[GbvBand]
    travel_intensity: DimensionAssessment[TravelIntensity]
    growth: DimensionAssessment[Growth]
    support_complexity: DimensionAssessment[SupportComplexity]
    evidence_sufficiency: DimensionAssessment[EvidenceSufficiency]
    misalignment_risk: DimensionAssessment[MisalignmentRisk]  # Advisory. The policy computes its own flags.
    contradictions: DimensionAssessment[Contradictions]

    def cited_ids(self) -> list[str]:
        return [i for name in type(self).model_fields for i in getattr(self, name).evidence_ids]


class Usage(StrictModel):
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    latency_ms: Count | None = None
    cost_usd: Annotated[Decimal, Field(ge=0)] | None = None  # Unknown if not measured. Never estimated here.


class ClassificationResult(StrictModel):
    provider: Provider
    model_id: NonEmptyStr
    model_version: str | None
    rubric_versions: dict[str, str]
    prompt_version: str | None  # None for Jev: it gets rubric questions, not a prompt.
    evidence_bundle_id: NonEmptyStr
    evidence_bundle_sha256: Sha256
    status: ClassificationStatus
    assessments: Assessments | None
    warnings: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    explanation_ref: str | None = None

    @model_validator(mode="after")
    def _assessments_when_ok(self) -> Self:
        if (self.status == ClassificationStatus.OK) != (self.assessments is not None):
            raise ValueError("assessments are required when status is ok, and absent otherwise")
        return self


# Routing and feedback ----------------------------------------------------


class RoutingDecision(StrictModel):
    """Set by the deterministic policy engine. A model never sets these fields."""

    decision_id: NonEmptyStr
    version: Annotated[int, Field(ge=1)]
    event_id: NonEmptyStr
    company_id: NonEmptyStr
    baseline_tier: Tier  # The §1.1 baseline from the lead inputs. It stays in later versions.
    prior_approved_tier: Tier | None  # None for version 1. A revision compares with this, not with the baseline.
    recommended_tier: Tier
    potential_tier: Tier | None
    tier_action: TierAction
    follow_up_priority: FollowUpPriority
    follow_up_action: FollowUpAction
    misalignment_risk: MisalignmentRisk
    supporting_evidence_ids: list[str]
    uncertainties: list[str]
    reason_codes: list[ReasonCode]
    rule_ids: Annotated[list[str], Field(min_length=1)]  # The policy rules that matched, for example R06_QUALIFY_GROWTH.
    provisional: bool
    review_triggers: list[str]
    needs_human_approval: bool
    previous_decision_id: str | None
    authoritative_provider: Provider | None  # None when no provider result was used (baseline fallback).
    status: StageStatus
    policy_version: NonEmptyStr
    decided_at: UtcDatetime
    last_tier_change_at: UtcDatetime | None = None  # For the revision cooldown. Kept through follow-up-only versions.
    # ADR-021: the verified evidence IDs that each matched rule used, for the sales explanation. Empty in old runs.
    rule_evidence: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _unique(self.supporting_evidence_ids, "supporting_evidence_ids")
        if self.last_tier_change_at is not None and self.last_tier_change_at > self.decided_at:
            raise ValueError("last_tier_change_at is after decided_at")
        if self.tier_action in (TierAction.UPGRADE, TierAction.DOWNGRADE) and self.last_tier_change_at != self.decided_at:
            raise ValueError("a tier change must set last_tier_change_at to decided_at")
        if (self.version == 1) != (self.prior_approved_tier is None):
            raise ValueError("prior_approved_tier is required after version 1, and only then")
        reference = self.prior_approved_tier if self.prior_approved_tier is not None else self.baseline_tier
        expected = {
            TierAction.UPGRADE: self.recommended_tier < reference,
            TierAction.DOWNGRADE: self.recommended_tier > reference,
            TierAction.KEEP: self.recommended_tier == reference,
            TierAction.REVIEW: self.recommended_tier == reference,
        }[self.tier_action]
        if not expected:
            raise ValueError(f"tier_action {self.tier_action} does not match the reference and recommended tiers")
        if self.potential_tier is not None and self.potential_tier >= self.recommended_tier:
            raise ValueError("potential_tier must be higher (a smaller number) than recommended_tier")
        if self.tier_action in (TierAction.UPGRADE, TierAction.DOWNGRADE) and not self.needs_human_approval:
            raise ValueError("a tier change needs human approval")
        return self


class PostSignupEvent(StrictModel):
    """Future evidence. Only the replay reads it. None is unknown; 0 is an observed zero."""

    event_id: NonEmptyStr
    company_id: NonEmptyStr
    window_start: UtcDatetime
    window_end: UtcDatetime
    observed_at: UtcDatetime
    travelers: Count | None
    bookings: Count | None
    growth_pct: Decimal | None  # Days 16-30 against days 1-15. "flat" is 0.
    booking_gbv_usd: UsdAmount | None  # Net of cancellations and refunds, in the window (ADR-011). Not in the supplied data.
    coverage_days: Annotated[int, Field(ge=0, le=366)] | None
    support_signals: list[str] = Field(default_factory=list)
    raw_text: str | None  # The source text, kept for audit.

    @model_validator(mode="after")
    def _window(self) -> Self:
        if not self.window_start < self.window_end <= self.observed_at:
            raise ValueError("need window_start < window_end <= observed_at")
        if self.growth_pct is not None and self.growth_pct < -100:
            raise ValueError("growth_pct cannot be below -100")
        return self


class DecisionRevision(StrictModel):
    revision_id: NonEmptyStr
    previous_decision_id: NonEmptyStr
    previous_version: Annotated[int, Field(ge=1)]
    post_signup_event_id: str | None  # None only for P01 (no record).
    action: RevisionAction
    new_decision: RoutingDecision | None  # None when nothing changed.
    changed_fields: list[str]
    follow_up_changed: bool
    reason_codes: list[ReasonCode]
    rule_ids: Annotated[list[str], Field(min_length=1)]
    new_evidence_ids: list[str] = Field(default_factory=list)
    next_review_at: UtcDatetime | None
    policy_version: NonEmptyStr
    revised_at: UtcDatetime

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.action == RevisionAction.NONE) != (self.post_signup_event_id is None):
            raise ValueError("action none means no post-signup record, and only then")
        if self.new_decision is not None:
            if self.new_decision.previous_decision_id != self.previous_decision_id:
                raise ValueError("new_decision must point to the previous decision")
            if self.new_decision.version != self.previous_version + 1:
                raise ValueError("new_decision.version must be previous_version + 1")
        if bool(self.changed_fields) != (self.new_decision is not None):
            raise ValueError("changed_fields and new_decision must agree")
        follow_up_fields = {"follow_up_action", "follow_up_priority"}
        if self.follow_up_changed != bool(follow_up_fields & set(self.changed_fields)):
            raise ValueError("follow_up_changed must agree with changed_fields")
        # The tier action that new_decision must carry. None: no new decision is allowed.
        allowed = {
            RevisionAction.NONE: None,
            RevisionAction.CONFIRM: TierAction.KEEP,
            RevisionAction.INVESTIGATE: TierAction.KEEP,
            RevisionAction.UPGRADE: TierAction.UPGRADE,
            RevisionAction.DOWNGRADE: TierAction.DOWNGRADE,
            RevisionAction.REVIEW: TierAction.REVIEW,
        }[self.action]
        if allowed is None and self.new_decision is not None:
            raise ValueError("action none cannot change the decision")
        if self.action in (RevisionAction.UPGRADE, RevisionAction.DOWNGRADE, RevisionAction.REVIEW):
            if self.new_decision is None:
                raise ValueError(f"action {self.action} needs a new_decision")
            if not self.new_decision.needs_human_approval:
                raise ValueError(f"action {self.action} needs human approval")
        if self.new_decision is not None and allowed is not None and self.new_decision.tier_action != allowed:
            raise ValueError(f"action {self.action} needs new_decision.tier_action {allowed}")
        return self


# Runs and evaluation -----------------------------------------------------


class RunManifest(StrictModel):
    run_id: NonEmptyStr
    scenario_id: NonEmptyStr
    created_at: UtcDatetime
    code_commit: str | None
    provider_mode: ProviderMode
    research_mode: ResearchMode
    input_sha256: Sha256
    evidence_bundle_sha256: Sha256 | None
    versions: dict[str, NonEmptyStr]  # schema, routing_policy, each rubric, each prompt, model IDs.
    config: dict[str, str | int | float | bool | None]
    stage_status: dict[str, StageStatus]
    blocked_reasons: list[str] = Field(default_factory=list)
    usage: dict[str, Usage] = Field(default_factory=dict)  # Per stage. Measured values only.
    elapsed_ms: Count | None = None

    @model_validator(mode="after")
    def _versions(self) -> Self:
        for key in ("schema", "routing_policy"):
            if key not in self.versions:
                raise ValueError(f"versions must record {key}")
        if StageStatus.BLOCKED in self.stage_status.values() and not self.blocked_reasons:
            raise ValueError("a blocked stage needs a reason")
        # A stage that ran must record what it used.
        required: set[str] = set()
        called = (StageStatus.OK, StageStatus.DEGRADED, StageStatus.FAILED)  # A failed call still used a model.
        for provider in Provider:
            if self.stage_status.get(f"classify_{provider.value}") in called:
                required |= {f"model.{provider.value}"} | {f"rubric.{r}" for r in Assessments.model_fields}
        if any(self.stage_status.get(f"classify_{p.value}") in called for p in Provider if p != Provider.JEV):
            required.add("prompt.classification")
        if missing := required - set(self.versions):
            raise ValueError(f"versions must record {sorted(missing)}")
        return self


class EvalResult(StrictModel):
    eval_id: NonEmptyStr
    run_id: NonEmptyStr
    manifest_version: NonEmptyStr
    scenario_id: NonEmptyStr
    split: Annotated[str, Field(pattern=r"^(development|holdout|synthetic)$")]
    scores: dict[str, float | None]  # None when the metric does not apply. Never 0 for unknown.
    passed_checks: list[str] = Field(default_factory=list)
    failed_checks: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    evaluated_at: UtcDatetime

