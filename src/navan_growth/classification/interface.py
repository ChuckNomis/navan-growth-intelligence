"""The shared classifier contract (MASTER_PLAN §8, ADR-003, ADR-008).

Bedrock and Jev adapters implement `Classifier`. Both get the same lead, the same
frozen EvidenceBundle and the same RubricSet. An adapter returns rubric labels only.
It never sets a tier. On a provider failure it returns a ClassificationResult with
a non-ok status, and it does not raise.
"""

from pathlib import Path
from typing import Protocol

import yaml
from pydantic import Field

from navan_growth.domain.enums import ValidationStatus
from navan_growth.domain.schemas import Assessments, ClassificationResult, EvidenceBundle, NormalizedLead, StrictModel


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


class Classifier(Protocol):
    def classify(
        self, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet
    ) -> ClassificationResult: ...
