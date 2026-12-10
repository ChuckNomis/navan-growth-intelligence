"""The shared classifier contract (MASTER_PLAN §8, ADR-003, ADR-008).

Bedrock and Jev adapters implement `Classifier`. Both get the same lead, the same
frozen EvidenceBundle and the same RubricSet. An adapter returns rubric labels only.
It never sets a tier. On a provider failure it returns a ClassificationResult with
a non-ok status, and it does not raise.
"""

import asyncio
import json
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import Field

from navan_growth.domain.enums import ClassificationStatus, Provider, ValidationStatus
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


def render_input(lead: NormalizedLead, bundle: EvidenceBundle) -> str:
    """The sanitized lead and the verified evidence, as JSON. Both providers get this same text.

    No supplied tier (it would anchor the answer) and no post-signup data (temporal isolation).
    Only verified evidence: `result_problems` refuses a citation of any other item. A conflict goes in
    only when all its operands are verified, so an unverified claim cannot reach the model through it.
    Raises ValueError for a changed bundle or a bundle of another company: call it in the adapter's try.
    """
    bundle.verify_sha256()
    if bundle.company_id != lead.canonical_company_id:
        raise ValueError(f"bundle company {bundle.company_id} is not lead company {lead.canonical_company_id}")
    verified = [e for e in bundle.evidence if e.validation_status == ValidationStatus.VERIFIED]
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
           "evidence": [e.model_dump(mode="json") for e in verified]},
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
