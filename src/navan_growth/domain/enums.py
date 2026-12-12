"""Enums for the domain contracts (MASTER_PLAN §7, §8, §9).

The rubric label enums must match the `choices` keys in `rubrics/*.yaml`.
The reason codes must match `policies/routing_policy.yaml`. Tests check both.
"""

from enum import IntEnum, StrEnum


class Tier(IntEnum):
    """A smaller number is a higher tier. An upgrade lowers the number."""

    SLG = 1
    PLG_CORE = 2
    GROWTH = 3


# Rubric labels (rubrics/*.yaml). The classifiers return these. They never set a tier.


class GbvBand(StrEnum):
    UNDER_100K = "under_100k"
    FROM_100K_TO_UNDER_500K = "100k_to_under_500k"
    FROM_500K = "500k_plus"
    UNKNOWN = "unknown"


class TravelIntensity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class Growth(StrEnum):
    DECLINING = "declining"
    STABLE = "stable"
    GROWING = "growing"
    RAPIDLY_GROWING = "rapidly_growing"
    UNKNOWN = "unknown"


class SupportComplexity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class EvidenceSufficiency(StrEnum):
    INSUFFICIENT = "insufficient"
    PARTIAL = "partial"
    SUFFICIENT = "sufficient"


class MisalignmentRisk(StrEnum):
    UNLIKELY = "unlikely"
    POSSIBLE = "possible"
    LIKELY = "likely"
    UNKNOWN = "unknown"


class Contradictions(StrEnum):
    NONE_DETECTED = "none_detected"
    MINOR = "minor"
    MATERIAL = "material"
    UNKNOWN = "unknown"


# Policy outputs (policies/routing_policy.yaml).


class TierAction(StrEnum):
    KEEP = "keep"
    UPGRADE = "upgrade"
    DOWNGRADE = "downgrade"
    REVIEW = "review"


class FollowUpPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FollowUpAction(StrEnum):
    SELF_SERVICE = "self_service"
    ONBOARDING_ASSIST = "onboarding_assist"
    SALES_QUALIFICATION = "sales_qualification"
    AE_REVIEW = "ae_review"
    RESEARCH_REVIEW = "research_review"


class RevisionAction(StrEnum):
    NONE = "none"  # P01: no post-signup record. Not the same as a record with zero activity.
    CONFIRM = "confirm"
    UPGRADE = "upgrade"
    DOWNGRADE = "downgrade"
    INVESTIGATE = "investigate"
    REVIEW = "review"  # P02: a lower recomputed tier goes to human review.


class ReasonCode(StrEnum):
    MISSING_GBV = "MISSING_GBV"
    MISSING_HEADCOUNT = "MISSING_HEADCOUNT"
    NEAR_THRESHOLD = "NEAR_THRESHOLD"
    NEAR_THRESHOLD_ABOVE = "NEAR_THRESHOLD_ABOVE"
    ENTITY_UNCERTAIN = "ENTITY_UNCERTAIN"
    STALE_EVIDENCE = "STALE_EVIDENCE"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    QUALIFY_GROWTH = "QUALIFY_GROWTH"
    GROWTH_UNKNOWN = "GROWTH_UNKNOWN"
    QUALIFIED_GBV_CROSSING = "QUALIFIED_GBV_CROSSING"
    QUALIFIED_DOWNWARD_CROSSING = "QUALIFIED_DOWNWARD_CROSSING"
    HEADCOUNT_CROSSING = "HEADCOUNT_CROSSING"
    HEADCOUNT_RANGE_SPANS_THRESHOLD = "HEADCOUNT_RANGE_SPANS_THRESHOLD"
    HIGH_SUPPORT_NEED = "HIGH_SUPPORT_NEED"
    EMPLOYEE_CRITERION_ONLY = "EMPLOYEE_CRITERION_ONLY"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    TIER_DISCREPANCY = "TIER_DISCREPANCY"
    LOW_SAMPLE = "LOW_SAMPLE"
    ADOPTION_DECLINE = "ADOPTION_DECLINE"
    ADOPTION_GROWTH = "ADOPTION_GROWTH"
    ADOPTION_NEAR_THRESHOLD = "ADOPTION_NEAR_THRESHOLD"
    HEADCOUNT_ESTIMATE_STALE = "HEADCOUNT_ESTIMATE_STALE"


# Providers and run configuration.


class Provider(StrEnum):
    BEDROCK = "bedrock"
    OPENAI = "openai"
    JEV = "jev"


class ProviderMode(StrEnum):
    BEDROCK = "bedrock"
    OPENAI = "openai"
    JEV = "jev"
    SHADOW = "shadow"  # The MODEL_PROVIDER model (OpenAI or Bedrock, ADR-016) is authoritative. Jev is recorded only.


class ResearchMode(StrEnum):
    LIVE = "live"
    FROZEN = "frozen"  # Replay a stored EvidenceBundle. No network calls.
    OFF = "off"


class StageStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"  # A fallback was used. The result is still valid.
    FAILED = "failed"
    BLOCKED = "blocked"  # A credential, an access or an approval is missing.
    SKIPPED = "skipped"


class ClassificationStatus(StrEnum):
    OK = "ok"
    INVALID_OUTPUT = "invalid_output"  # Failed validation after the bounded retry.
    TIMEOUT = "timeout"
    GUARDRAIL_BLOCKED = "guardrail_blocked"
    UNAVAILABLE = "unavailable"
    NOT_AUTHORIZED = "not_authorized"


# Evidence (MASTER_PLAN §6.1, rubrics/source_quality.yaml).


class SourceType(StrEnum):
    OFFICIAL_SITE = "official_site"
    OFFICIAL_FILING = "official_filing"
    COMPANY_REGISTRY = "company_registry"
    PRESS_RELEASE = "press_release"
    NEWS = "news"
    JOB_POSTING = "job_posting"
    COMPANY_PAGE = "company_page"  # A permitted company-level profile page. Never a personal profile.
    OTHER = "other"


class RetrievalStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"  # URL check or guardrail. Treat the content as missing.


class EvidenceType(StrEnum):
    """The keys match `freshness_days` in rubrics/source_quality.yaml where a window exists."""

    IDENTITY = "identity"
    HEADCOUNT = "headcount"
    HIRING = "hiring"
    FOOTPRINT = "footprint"
    FUNDING = "funding"
    OFFICIAL_FILING = "official_filing"
    TRAVEL = "travel"
    GROWTH = "growth"
    SUPPORT = "support"
    BUSINESS_MODEL = "business_model"
    SPEND = "spend"  # A budget, a T&E figure or a proxy. It never supersedes the entered GBV.
    BOOKING_GBV = "booking_gbv"  # Actual annual booking value. Only this type can supersede the entered GBV (R04, R11).
    OTHER = "other"


class Reliability(StrEnum):
    DIRECT_PRIMARY = "direct_primary"
    CORROBORATED_INDEPENDENT = "corroborated_independent"
    INDIRECT_PROXY = "indirect_proxy"
    WEAK_UNKNOWN = "weak_unknown"


class InferenceStrength(StrEnum):
    DIRECT = "direct"
    PROXY = "proxy"
    NONE = "none"


class Freshness(StrEnum):
    CURRENT = "current"
    STALE = "stale"
    UNKNOWN = "unknown"  # No publication date. Not "current" because it was fetched today.


class EntityScope(StrEnum):
    ENTITY = "entity"  # The company at the supplied domain.
    PARENT = "parent"
    SUBSIDIARY = "subsidiary"
    GROUP = "group"
    BRAND = "brand"
    UNKNOWN = "unknown"


class EntityMatch(StrEnum):
    CONFIRMED = "confirmed"
    UNCERTAIN = "uncertain"
    MISMATCH = "mismatch"


class ValidationStatus(StrEnum):
    VERIFIED = "verified"  # The excerpt matches the retrieved text, and the source ID exists.
    EXCERPT_MISMATCH = "excerpt_mismatch"
    UNKNOWN_SOURCE = "unknown_source"
    GUARDRAIL_BLOCKED = "guardrail_blocked"


class ResearchCompleteness(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"  # The budget stopped the research, or some retrievals failed.
    FAILED = "failed"
    NOT_RUN = "not_run"


class ConflictMateriality(StrEnum):
    MINOR = "minor"
    MATERIAL = "material"  # The values lead to different tiers.
