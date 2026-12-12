"""The shared classifier contract (MASTER_PLAN §8, ADR-003, ADR-008).

Bedrock and Jev adapters implement `Classifier`. Both get the same lead, the same
frozen EvidenceBundle and the same RubricSet. An adapter returns rubric labels only.
It never sets a tier. On a provider failure it returns a ClassificationResult with
a non-ok status, and it does not raise.
"""

import asyncio
import json
import os
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import Field

from navan_growth.domain.enums import (
    ClassificationStatus, EntityScope, EvidenceType, Freshness, Growth, Provider, ValidationStatus,
)
from navan_growth.research.tools import _NOT_OPEN, effective_scope, job_page, observed_open
from navan_growth.domain.schemas import (
    Assessments, ClassificationResult, EvidenceBundle, NormalizedLead, StrictModel, Usage,
)


class Rubric(StrictModel):
    id: str
    version: str
    status: str
    applies_to: str
    question: str
    constraints: list[str]
    choices: dict[str, str]
    guidance: list[str] = Field(default_factory=list)
    horizon_months: list[int] | None = None
    advisory: bool = False


class RubricSet(StrictModel):
    rubrics: dict[str, Rubric]

    def versions(self) -> dict[str, str]:
        return {rid: r.version for rid, r in self.rubrics.items()}


def load_rubrics(directory: Path) -> RubricSet:
    """Load the classifier rubrics. `source_quality.yaml` is applied by the code, so it is not loaded."""
    rubrics = {}
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data.get("applies_to") == "initial_assessment":
            if data["id"] in rubrics:
                raise ValueError(f"duplicate rubric id {data['id']} in {path}")
            rubrics[data["id"]] = Rubric.model_validate(data)
    expected = set(Assessments.model_fields)
    if set(rubrics) != expected:
        raise ValueError(f"rubric set mismatch in {directory}: expected {sorted(expected)}, found {sorted(rubrics)}")
    return RubricSet(rubrics=rubrics)


def result_problems(
    result: ClassificationResult, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet
) -> list[str]:
    """The mandatory check before routing. Any problem means the policy engine applies R01.

    The schema cannot see the bundle or the lead, so these cross-object checks live here.
    The excerpt-against-page check happens earlier, when the bundle is built (Phase 3).
    """
    problems = []
    try:
        bundle.verify_sha256()
    except ValueError as error:
        problems.append(str(error))
    if bundle.company_id != lead.canonical_company_id:
        problems.append(f"bundle company {bundle.company_id} is not lead company {lead.canonical_company_id}")
    if (result.evidence_bundle_id, result.evidence_bundle_sha256) != (bundle.bundle_id, bundle.bundle_sha256):
        problems.append("result refers to a different evidence bundle")
    if result.rubric_versions != rubrics.versions():
        problems.append("result rubric versions differ from the rubric set")
    if result.assessments is not None:
        cited = result.assessments.cited_ids()
        if unknown := bundle.unknown_ids(cited):
            problems.append(f"unknown evidence IDs cited: {sorted(unknown)}")
        unverified = {e.evidence_id for e in bundle.evidence if e.validation_status != ValidationStatus.VERIFIED}
        if bad := unverified & set(cited):
            problems.append(f"unverified evidence cited: {sorted(bad)}")
        if bad := {e.evidence_id for e in bundle.evidence if not usable(e, lead)} & set(cited) - unverified:
            problems.append(f"evidence of unknown scope cited: {sorted(bad)}")
    return problems


def load_prompt(path: Path) -> tuple[str, str]:
    """Return (version, text) of a prompt file with a YAML front matter that has a `version`."""
    _, header, text = path.read_text(encoding="utf-8").split("---\n", 2)
    return str(yaml.safe_load(header)["version"]), text.strip()


def question_text(rubric: Rubric, choices: list[str] | None = None) -> str:
    """One rubric as question text. Both providers get this same text (ADR-003).

    `choices` limits the listed choices (Jev answers `Uncertain` in place of `unknown`, ADR-009 item 3).
    """
    lines = [rubric.question, "Constraints:", *(f"- {c}" for c in rubric.constraints), "Choices:"]
    lines += [f"- {label}: {meaning}" for label, meaning in rubric.choices.items()
              if choices is None or label in choices]
    if rubric.guidance:
        lines += ["Guidance:", *(f"- {g}" for g in rubric.guidance)]
    return "\n".join(lines)


def usable(e, lead: NormalizedLead) -> bool:
    """A classifier may see and cite the item. Unknown scope: it can be about another company (ADR-017),
    unless it is from the lead's linked LinkedIn page (ADR-018, effective_scope).
    Parent, group, subsidiary and brand items stay: they are labeled context about this company's group."""
    return (e.validation_status == ValidationStatus.VERIFIED
            and effective_scope(e, lead.canonical_domain, lead.lead.company_name) != EntityScope.UNKNOWN)


def _shown(e, lead: NormalizedLead) -> dict:
    """One item as the classifier sees it: the effective scope (ADR-018) and, for a live job page, the date
    the code observed it open (ADR-019). The stored item does not change, so the bundle digest stays."""
    item = e.model_dump(mode="json") | {"scope": effective_scope(e, lead.canonical_domain, lead.lead.company_name).value}
    if (seen := observed_open(e, lead.canonical_domain, lead.lead.company_name)) is not None:
        item["observed_open_on"] = seen.isoformat()
    return item


def current_roles(verified: list, lead: NormalizedLead) -> dict:
    """ADR-020: the distinct current roles of the company, counted by code, so the model does not count (P-003,
    run 20261211T211119Z: five current roles, the model saw two). A role is current when its item is fresh or was
    observed open on a live job page. Entity scope only: a parent's roles are not this company's growth. Only a role
    from a job page counts, never a closed one, and its first line must look like a title, not a hiring statement.
    ADR-025: one role on two pages can have two wordings ('Corporate Counsel', 'Corporate Counsel Legal • London',
    P-007). A title that starts with a title of another page, or the other way, is the same role. Titles of one page
    stay separate. The page with the most roles goes first.
    shortcut: the first excerpt line is the role key. One title in two cities counts once, and two roles on two pages
    where one title starts with the other count once: too low, not too high. Other wordings still count twice.
    The title test is a shape check (short, no sentence end); a short slogan on a careers page can still pass.
    ADR-022: of the www and apex copies of one page, only the copy with the most roles counts."""
    pages: dict[str, dict[str, str]] = {}  # URL -> title -> the first evidence ID.
    for e in verified:
        domain, name = lead.canonical_domain, lead.lead.company_name
        if (e.evidence_type == EvidenceType.HIRING and job_page(e.source_url, domain, name)
                and not _NOT_OPEN.search(e.excerpt)
                and effective_scope(e, domain, name) == EntityScope.ENTITY
                and (e.freshness == Freshness.CURRENT or observed_open(e, domain, name))):
            title = next((line for line in e.excerpt.splitlines() if line.strip()), "").replace("\\", "").lstrip("#* \t")
            title = " ".join(title.lower().split())
            if title and len(title) <= 80 and not title.endswith((".", "!", "?")):
                pages.setdefault(e.source_url, {}).setdefault(title, e.evidence_id)
    best: dict[str, dict[str, str]] = {}
    for url, titles in pages.items():
        key = url.replace("://www.", "://", 1)  # The query stays: ?page=2 lists other roles.
        best[key] = max(best.get(key, {}), titles, key=len)
    roles: dict[str, str] = {}
    for titles in sorted(best.values(), key=len, reverse=True):
        roles |= {t: i for t, i in titles.items() if not any(_same_role(t, r) for r in roles)}
    return {"distinct_current_roles": len(roles), "evidence_ids": [e.evidence_id for e in verified
                                                                   if e.evidence_id in roles.values()]}


def _same_role(a: str, b: str) -> bool:
    """The shorter title is the start of the longer one, at the end of a word."""
    short, long = sorted((a, b), key=len)
    return long.startswith(short) and not long[len(short):len(short) + 1].isalnum()


def growth_problem(assessments: Assessments, lead: NormalizedLead, bundle: EvidenceBundle) -> str | None:
    """ADR-020: growth from open roles alone needs 3 or more distinct current roles (rubric growth v1.4). The two
    country branch must cite the footprint items of the countries, so it does not come here. P-007, run
    20261211T221702Z: growing on two roles, against the rubric. None when the label is consistent.
    shortcut: model output only; Jev gives no evidence IDs, so its label is not checked (also in the jev mode)."""
    growth = assessments.growth  # Run 20261211T223318Z: P-007 growing on two roles and one undated growth item.
    if growth.label not in (Growth.GROWING, Growth.RAPIDLY_GROWING):
        return None
    items = {e.evidence_id: e for e in bundle.evidence}
    cited = [items[i] for i in growth.evidence_ids if i in items]
    if any(e.evidence_type != EvidenceType.HIRING and e.freshness == Freshness.CURRENT for e in cited):
        return None  # Other current growth evidence: the model's judgment stands. Undated or stale does not count (P-007).
    roles = current_roles([e for e in bundle.evidence if usable(e, lead)], lead)["distinct_current_roles"]
    if roles >= 3:
        return None
    return (f"growth {growth.label.value} cites no current evidence other than hiring items, and there are {roles} distinct current roles "
            "(3 needed): label set to unknown")


def render_input(lead: NormalizedLead, bundle: EvidenceBundle) -> str:
    """The sanitized lead and the verified evidence, as JSON. Both providers get this same text.

    No supplied tier (it would anchor the answer) and no post-signup data (temporal isolation).
    Only usable evidence (verified, scope not unknown): `result_problems` refuses a citation of any other item. A conflict goes in
    only when all its operands are verified, so an unverified claim cannot reach the model through it.
    Raises ValueError for a changed bundle or a bundle of another company: call it in the adapter's try.
    """
    bundle.verify_sha256()
    if bundle.company_id != lead.canonical_company_id:
        raise ValueError(f"bundle company {bundle.company_id} is not lead company {lead.canonical_company_id}")
    verified = [e for e in bundle.evidence if usable(e, lead)]
    verified_ids = {e.evidence_id for e in verified}
    payload = {
        "lead": {
            "company_name": lead.lead.company_name,
            "company_domain": lead.canonical_domain,
            "entity_match": lead.entity_match.value,
            "entered_gbv_usd": None if lead.lead.entered_gbv_usd is None else str(lead.lead.entered_gbv_usd),
            "estimated_employee_count": lead.lead.estimated_employee_count,
            "estimate_as_of": None if lead.lead.estimate_as_of is None else lead.lead.estimate_as_of.isoformat(),
        },
        "evidence_bundle": bundle.model_dump(
            mode="json", include={"bundle_id", "as_of", "missing_fields", "research_completeness"})
        | {"conflicts": [c.model_dump(mode="json") for c in bundle.conflicts if set(c.evidence_ids) <= verified_ids],
           "current_hiring": current_roles(verified, lead),
           "evidence": [_shown(e, lead) for e in verified]},
    }
    return json.dumps(payload, indent=1, ensure_ascii=False)


def failed_result(provider: Provider, model_id: str, bundle: EvidenceBundle, rubrics: RubricSet,
                  status: ClassificationStatus, warning: str, prompt_version: str | None = None,
                  usage: Usage | None = None) -> ClassificationResult:
    return ClassificationResult(
        provider=provider, model_id=model_id, model_version=None, rubric_versions=rubrics.versions(),
        prompt_version=prompt_version, evidence_bundle_id=bundle.bundle_id,
        evidence_bundle_sha256=bundle.bundle_sha256, status=status, assessments=None, warnings=[warning],
        usage=usage or Usage())


def scrub(text: str) -> str:
    """Remove every credential value in the environment (docs/security.md T8). Before any cut, so no key prefix stays."""
    for key, value in os.environ.items():
        if value and len(value) >= 8 and any(w in key.upper() for w in ("KEY", "SECRET", "TOKEN", "PASSWORD")):
            text = text.replace(value, "[secret]")
    return text


def error_status(error: BaseException) -> ClassificationStatus:
    """Map a provider exception to a status by name, so this module needs no SDK import."""
    names = {type(e).__name__ for e in (error, error.__cause__) if e is not None}
    text = str(error)
    if any("Timeout" in n for n in names):
        return ClassificationStatus.TIMEOUT
    if names & {"StructuredOutputException", "ValidationError", "MaxTokensReachedException"}:
        return ClassificationStatus.INVALID_OUTPUT
    if "NoCredentialsError" in names or "AccessDenied" in text or "UnrecognizedClient" in text or "API key" in text or " 401" in text or " 403" in text:
        return ClassificationStatus.NOT_AUTHORIZED
    return ClassificationStatus.UNAVAILABLE


def run_with_deadline(call: Callable[[], Awaitable], seconds: float):
    """Run a provider coroutine under one total deadline (retries included). Return at the deadline.

    A new event loop in a daemon thread, so a caller that already runs a loop can call it too, and a
    blocked SDK thread cannot hold the caller after the deadline. Python cannot kill that thread: it ends
    at its own HTTP timeout, and the caller must ignore what it records later (ResearchSession.close).
    On the deadline it raises TimeoutError, which `error_status` maps to timeout.
    """
    box: dict = {}

    def target():
        try:
            box["result"] = asyncio.run(asyncio.wait_for(call(), seconds))
        except BaseException as error:  # Re-raised in the caller.
            box["error"] = error
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds + 1)  # The loop needs a moment to cancel; then stop waiting.
    if thread.is_alive():
        raise TimeoutError(f"no result within {seconds} s")
    if "error" in box:
        raise box["error"]
    return box["result"]


class Classifier(Protocol):
    def classify(
        self, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet
    ) -> ClassificationResult: ...
