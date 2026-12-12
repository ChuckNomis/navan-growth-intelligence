"""Evidence extraction and the frozen bundle (MASTER_PLAN §6.1, §7; docs/security.md T2).

One structured model call (OpenAI or Bedrock, ADR-016) for each retrieved page. The model output is untrusted: the code checks the
source ID and matches the excerpt against the retrieved text. The code, not the model, sets the URL, the
dates, the reliability, the inference strength and the freshness.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from navan_growth.classification.interface import error_status, load_prompt, run_with_deadline
from navan_growth.domain.enums import (
    EntityMatch, EntityScope, EvidenceType, Freshness, InferenceStrength, Reliability, ResearchCompleteness,
    RetrievalStatus, SourceType, StageStatus, ValidationStatus,
)
from navan_growth.domain.schemas import (
    Evidence, EvidenceBundle, ExtractedObservation, ExtractionResult, NormalizedLead, SourceDocument, Usage,
)
from navan_growth.research.tools import ResearchSession, _page_key, identity_page, job_board, linked_company_page
from navan_growth.research.validation import (
    HEADCOUNT_WORDS, count_in_excerpt, freshness, range_in_excerpt, usd_in_excerpt, value_in_excerpt,
)

PROMPT = Path(__file__).resolve().parents[3] / "prompts" / "evidence_extraction.md"
ROLE_FACTS = (EvidenceType.HIRING, EvidenceType.FOOTPRINT)  # ADR-025: the only facts that the job board check covers.
# One page, one bounded retry. ADR-025: 2 turns and 20,000 tokens stopped 23 page extractions before a result.
LIMITS = {"turns": 3, "structured_output_attempts": 2, "total_tokens": 30_000}
DEADLINE_S = 60
MAX_OUTPUT_TOKENS = 3000  # ADR-020: 2,000 cut 11 job pages (run 20261211T155824Z); the prompt also caps the roles.
# docs/architecture.md §10, raised by ADR-013. Pages after the budget are skipped.
BUDGET_INPUT_TOKENS = 100_000  # ADR-013, ADR-015: 14 pages of about 5,300 input tokens.
BUDGET_OUTPUT_TOKENS = 24_000  # ADR-015: 1,200 to 1,900 output tokens a page; 8,000 stopped after 5 to 7 pages.
OFFICIAL_CHARS = 600  # Enough for the home page title and description.
EXCERPT_CHARS = (12, 300)  # Shorter matches anything; longer is not a short passage (the prompt says 300).
# A value that can move a tier must name its fact next to the number, not only in the model's label.
# shortcut: keyword check, not a parser. "500 customers" fails; an unusual wording fails closed (no value).
FACT_WORDS = {
    EvidenceType.HEADCOUNT: HEADCOUNT_WORDS,
    # A booking word and a USD amount; a budget, an allowance, a per diem or a stipend is not bookings (ADR-011 item 1).
    EvidenceType.BOOKING_GBV: re.compile(r"^(?!.*\b(budgets?|allowances?|per diems?|stipends?)\b)(?=.*(\$|\busd\b))"
                                         r".*\b(booked|bookings?)\b"),
}
# A source that states the fact for its own dimension is direct. These types are proxies by definition.
PROXY_TYPES = {EvidenceType.SPEND, EvidenceType.BUSINESS_MODEL, EvidenceType.OTHER}
# The dimensions that the policy needs. A missing one is recorded in the bundle (missing is not zero).
MATERIAL = {"headcount": {EvidenceType.HEADCOUNT}, "travel": {EvidenceType.TRAVEL},
            "footprint": {EvidenceType.FOOTPRINT}, "growth": {EvidenceType.GROWTH, EvidenceType.HIRING}}
# A parked or for-sale domain names itself, not a company: no identity item from it.
_PARKED = re.compile(r"\b(domain (name )?(is |may be )?for sale|\.[a-z]{2,} (is |may be )?for sale|buy this domain"
                     r"|make an offer|parked (free|domain)|domain parking)\b")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                         " ": " "})


@dataclass
class ExtractionOutcome:
    evidence: list[Evidence]
    status: StageStatus
    prompt_version: str
    usage: Usage = field(default_factory=Usage)
    warnings: list[str] = field(default_factory=list)
    possible_conflicts: list[str] = field(default_factory=list)  # Model text. For review, not a Conflict.
    missing_information: list[str] = field(default_factory=list)  # Model text, for example the role total of a capped page.


def normalize_text(text: str) -> str:
    """Whitespace, quotes, dashes and case only. No fuzzy match: a changed word fails."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().casefold()


def reliability(source: SourceDocument, scope: EntityScope) -> Reliability:
    """rubrics/source_quality.yaml. A single news article is not corroborated, so it is weak_unknown."""
    if scope != EntityScope.ENTITY:
        return Reliability.WEAK_UNKNOWN  # Scope not clear: do not merge (rule 3).
    if source.scope == EntityScope.ENTITY and source.source_type in (SourceType.OFFICIAL_SITE, SourceType.PRESS_RELEASE):
        return Reliability.DIRECT_PRIMARY
    if source.source_type in (SourceType.JOB_POSTING, SourceType.COMPANY_PAGE, SourceType.COMPANY_REGISTRY):
        # shortcut: a registry is direct_primary for its legal entity, but the code cannot yet link it to the domain.
        return Reliability.INDIRECT_PROXY
    return Reliability.WEAK_UNKNOWN


def to_evidence(obs: ExtractedObservation, source: SourceDocument, text: str, evidence_id: str,
                as_of: datetime) -> tuple[Evidence, list[str]]:
    warnings = []
    excerpt = normalize_text(obs.supporting_excerpt)
    if obs.source_id != source.source_id:
        status = ValidationStatus.UNKNOWN_SOURCE
    elif EXCERPT_CHARS[0] <= len(excerpt) <= EXCERPT_CHARS[1] and excerpt in normalize_text(text):
        status = ValidationStatus.VERIFIED
    else:
        status = ValidationStatus.EXCERPT_MISMATCH
    value = obs.value
    if value is not None and not (value_in_excerpt(value.low, obs.supporting_excerpt)
                                  and value_in_excerpt(value.high, obs.supporting_excerpt)
                                  or range_in_excerpt(value.low, value.high, obs.supporting_excerpt)):
        warnings.append(f"{evidence_id}: value {value.low}-{value.high} {value.unit} is not written in the excerpt; dropped")
        value = None
    if value is not None and obs.evidence_type == EvidenceType.BOOKING_GBV and not usd_in_excerpt(value.low, obs.supporting_excerpt):
        warnings.append(f"{evidence_id}: the booking value is not written as a USD amount in the excerpt; value dropped")
        value = None
    words = FACT_WORDS.get(obs.evidence_type)
    if value is not None and words is not None and not words.search(excerpt):
        warnings.append(f"{evidence_id}: the excerpt does not name the {obs.evidence_type.value} fact; value dropped")
        value = None
    if (value is not None and obs.evidence_type == EvidenceType.HEADCOUNT and value.low == value.high
            and not count_in_excerpt(value.low, obs.supporting_excerpt)):
        warnings.append(f"{evidence_id}: the count is not next to a headcount word in the excerpt; value dropped")
        value = None
    # A type without a day window stays unknown: the code cannot check a filing calendar yet.
    fresh = freshness(obs.evidence_type, source.published_at, as_of) or Freshness.UNKNOWN
    return Evidence(
        evidence_id=evidence_id, source_id=source.source_id, source_url=source.url, evidence_type=obs.evidence_type,
        observation=obs.observation, excerpt=obs.supporting_excerpt, value=value, scope=obs.scope,
        retrieved_at=source.retrieved_at, published_at=source.published_at,
        # A parked or for-sale page describes no company: its items cannot confirm the entity or supersede.
        reliability=Reliability.WEAK_UNKNOWN if _PARKED.search(normalize_text(text)) else reliability(source, obs.scope),
        freshness=fresh,
        # A company page gives a size range or a member count, never an exact headcount (source_quality rules).
        inference_strength=InferenceStrength.PROXY if obs.evidence_type in PROXY_TYPES
        or source.source_type == SourceType.COMPANY_PAGE else InferenceStrength.DIRECT,
        validation_status=status), warnings


def extract_evidence(lead: NormalizedLead, session: ResearchSession, as_of: datetime,
                     agent_factory: Callable[[str], Any]) -> ExtractionOutcome:
    """Never raises. A page whose call fails gives no evidence and a warning (docs/architecture.md §9)."""
    version, system = load_prompt(PROMPT)
    evidence, warnings, conflicts, missing = [], [], [], []
    tokens_in = tokens_out = 0
    pages = [s for s in session.sources if s.retrieval_status == RetrievalStatus.OK]
    copies: set[tuple] = set()  # ADR-022: www and apex often give the same text. One good model call is sufficient.
    failed = 0
    home = next((s for s in pages if s.url == session.home_url), None)
    # The official site's own words, so the model can see when an off-domain page is about another business.
    official = " ".join(session.contents[home.source_id].split())[:OFFICIAL_CHARS] if home else "not retrieved"
    official = re.sub(r"</?\s*(official_site|document)\s*>", " ", official, flags=re.IGNORECASE)  # Data cannot close its tag.
    names = _names(lead)

    def names_company(source: SourceDocument) -> bool:
        return any(re.search(_name_pattern(n), normalize_text(session.contents[source.source_id])) for n in names)

    def board(source: SourceDocument) -> str | None:
        return job_board(source.url, lead.canonical_domain, lead.lead.company_name)

    # ADR-025: a job board is the company's when its slug matches and one of its pages names the company.
    own_boards = {board(s) for s in pages if board(s) and names_company(s)}
    for source in pages:
        # The date is in the key: the phone mask hides an ISO date in the text.
        copy = (_page_key(source.url), source.published_at, normalize_text(session.contents[source.source_id]))
        if copy in copies:
            warnings.append(f"{source.source_id}: the same text as another copy of this page; not extracted again")
            continue
        if tokens_in >= BUDGET_INPUT_TOKENS or tokens_out >= BUDGET_OUTPUT_TOKENS:
            failed += 1
            warnings.append(f"{source.source_id}: skipped, the extraction token budget for this lead is used")
            continue
        text = session.contents[source.source_id]
        on_domain = source.scope == EntityScope.ENTITY
        prompt = (f"Company: {lead.lead.company_name}\nDomain: {lead.canonical_domain}\n"
                  f"source_id: {source.source_id}\nURL: {source.url}\n"
                  f"On the supplied domain: {'yes' if on_domain else 'no'}\n"
                  + ("" if on_domain else f"<official_site>\n{official}\n</official_site>\n")
                  + f"<document>\n{text}\n</document>")
        # An off-domain page that does not name the company is not about it (a job board of a same-word company).
        own_board = board(source) in own_boards
        named = on_domain or names_company(source)
        # ADR-018: the LinkedIn page of the lead by its URL slug. Its Tavily text has no website link to compare.
        linked = linked_company_page(source.url, lead.canonical_domain, lead.lead.company_name)
        try:
            agent = agent_factory(system)
            result = run_with_deadline(lambda: agent.invoke_async(
                prompt, structured_output_model=ExtractionResult, limits=LIMITS), DEADLINE_S)
        except Exception as error:
            failed += 1
            warnings.append(f"{source.source_id}: extraction {error_status(error).value}: {type(error).__name__}")
            continue
        usage = result.metrics.accumulated_usage
        tokens_in += usage.get("inputTokens") or 0
        tokens_out += usage.get("outputTokens") or 0
        out = result.structured_output
        if str(result.stop_reason).startswith("limit_") or not isinstance(out, ExtractionResult):
            failed += 1
            warnings.append(f"{source.source_id}: no valid ExtractionResult ({result.stop_reason})")
            continue
        copies.add(copy)  # Only after a valid result: a failed call leaves the other copy as the second try.
        conflicts += [f"{source.source_id}: {c}" for c in out.possible_conflicts]
        missing += [f"{source.source_id}: {m}" for m in out.missing_information]
        if linked and any(o.scope == EntityScope.UNKNOWN for o in out.observations):
            warnings.append(f"{source.source_id}: the LinkedIn slug matches the lead; scope unknown set to entity")
        elif not named and any(o.scope == EntityScope.ENTITY and not (own_board and o.evidence_type in ROLE_FACTS)
                               for o in out.observations):
            warnings.append(f"{source.source_id}: the page does not name {lead.lead.company_name}; scope set to unknown")
        if own_board and any(o.scope == EntityScope.UNKNOWN and o.evidence_type in ROLE_FACTS for o in out.observations):
            warnings.append(f"{source.source_id}: the job board is the company's; scope unknown of its roles set to entity")
        for obs in out.observations:
            own = linked or own_board and obs.evidence_type in ROLE_FACTS
            if own and obs.scope == EntityScope.UNKNOWN:
                obs = obs.model_copy(update={"scope": EntityScope.ENTITY})
            elif not named and not own and obs.scope == EntityScope.ENTITY:
                obs = obs.model_copy(update={"scope": EntityScope.UNKNOWN})
            item, notes = to_evidence(obs, source, text, f"E{len(evidence) + 1}", as_of)
            evidence.append(item)
            warnings += notes
    identity, note = home_identity(lead, session, f"E{len(evidence) + 1}", as_of)
    evidence += [identity] if identity else []
    warnings += [note] if note else []
    if not pages:
        status = StageStatus.SKIPPED
    elif failed == len(pages):
        status = StageStatus.FAILED
    else:
        status = StageStatus.DEGRADED if failed else StageStatus.OK
    return ExtractionOutcome(evidence, status, version, Usage(input_tokens=tokens_in, output_tokens=tokens_out),
                             warnings, conflicts, missing)


def build_bundle(lead: NormalizedLead, evidence: list[Evidence], completeness: ResearchCompleteness,
                 as_of: datetime, provenance: str, trace_ref: str | None) -> EvidenceBundle:
    """Freeze the bundle. Every item stays, also the failed ones, for the audit; the stages read only verified items."""
    verified = {e.evidence_type for e in evidence if e.validation_status == ValidationStatus.VERIFIED}
    missing = sorted(name for name, kinds in MATERIAL.items() if not kinds & verified)
    draft = EvidenceBundle.model_construct(
        bundle_id=f"bundle-{lead.canonical_company_id}-{as_of:%Y%m%dT%H%M%SZ}", bundle_sha256="0" * 64,
        company_id=lead.canonical_company_id, as_of=as_of, evidence=evidence, missing_fields=missing, conflicts=[],
        research_completeness=completeness, provenance=provenance, research_trace_ref=trace_ref)
    return EvidenceBundle.model_validate_json(
        draft.model_copy(update={"bundle_sha256": draft.compute_sha256()}).model_dump_json())


_LEGAL_FORM = r"(?:ltd|limited|llp|plc|inc|llc|gmbh)"


def _names(lead: NormalizedLead) -> set[str]:
    """The lead's company name, also without a legal suffix, normalized. A domain alone names no company."""
    name = normalize_text(lead.lead.company_name)
    short = re.sub(rf"\b{_LEGAL_FORM}\.?$", "", name).strip(" ,.")
    return {n for n in (name, short) if len(n) >= 3}


def _name_pattern(name: str) -> str:
    """The name as a word. 'example' in 'example.com' is the domain, not the name (a dot and a letter follow)."""
    return rf"(?<![\w.]){re.escape(name)}(?![\w]|\.\w)"


def _legal_name_pattern(name: str) -> str:
    return rf"(?<![\w.]){re.escape(name)},?\s+{_LEGAL_FORM}\b"


def home_identity(lead: NormalizedLead, session: ResearchSession, evidence_id: str,
                  as_of: datetime) -> tuple[Evidence | None, str | None]:
    """The entity check by code (ADR-013): a verified identity item when the home page of the supplied domain, or its
    about page (ADR-024: a home page can show the name as a picture only), names the company. No model call.
    ADR-026: also a contact page that gives the name in its legal form ("Example Ltd"). Privacy and terms pages are
    not read: they also name processors, group companies and former owners.
    A parked page, or a page that names another company (a redirect), gives no item.
    shortcut: a name match on the page text; a short common name can match by chance. The review flow checks it.
    """
    source = next((s for s in session.sources if s.url == session.home_url
                   and s.retrieval_status == RetrievalStatus.OK), None)
    if source is None:
        return None, "home page not retrieved: no entity check by code" if session.home_url else None
    if _PARKED.search(normalize_text(session.contents[source.source_id])):
        return None, f"{source.source_id}: the home page is a parked or for-sale page"
    others = [s for s in session.sources if s.retrieval_status == RetrievalStatus.OK and s.scope == EntityScope.ENTITY
             and s.source_type == SourceType.OFFICIAL_SITE and s is not source and identity_page(s.url)]
    checks = [(s, _name_pattern(n) if identity_page(s.url) != "contact" else _legal_name_pattern(n))
              for s in [source, *others] for n in sorted(_names(lead), key=len, reverse=True)]
    for page, pattern in checks:
        text = session.contents[page.source_id]
        if match := re.search(pattern, text, re.IGNORECASE):
            excerpt = " ".join(text[max(0, match.start() - 80):match.end() + 120].split())
            obs = ExtractedObservation(source_id=page.source_id, evidence_type=EvidenceType.IDENTITY,
                                       observation=f"{page.url} names "
                                                   f"{lead.lead.company_name} (code check, no model).",
                                       supporting_excerpt=excerpt, scope=EntityScope.ENTITY)
            item, _ = to_evidence(obs, page, text, evidence_id, as_of)
            if item.validation_status == ValidationStatus.VERIFIED:
                return item, None
    return None, f"{source.source_id}: the home page and the about and contact pages do not name {lead.lead.company_name}"


def entity_match(lead: NormalizedLead, bundle: EvidenceBundle) -> EntityMatch:
    """Research confirms the identity (R02): a verified identity fact from the official site of the supplied
    domain whose excerpt names the company (a domain alone is not enough). The model's label alone is not enough.

    Otherwise the match stays as it was. The code never sets `mismatch` by itself: that needs review.
    shortcut: a name match, not a registry link. A same-name group page on the domain can still confirm.
    """
    names = _names(lead)
    confirmed = any(e.evidence_type == EvidenceType.IDENTITY and e.scope == EntityScope.ENTITY
                    and e.reliability == Reliability.DIRECT_PRIMARY and e.validation_status == ValidationStatus.VERIFIED
                    and any(re.search(_name_pattern(n), normalize_text(e.excerpt)) for n in names)
                    for e in bundle.evidence)
    return EntityMatch.CONFIRMED if confirmed else lead.entity_match
