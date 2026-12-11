"""Jev classifier (ADR-009 items 2 and 3): one closed question for each rubric, through TypeSafeDecisionModel.

Jev gives no evidence IDs, so `evidence_ids` stay empty. Do not invent them.
"""

from typing import Any

from pydantic import ValidationError

from navan_growth.classification.interface import (
    RubricSet, error_status, failed_result, question_text, render_input, run_with_deadline, scrub,
)
from navan_growth.domain.enums import ClassificationStatus, Provider
from navan_growth.domain.schemas import Assessments, ClassificationResult, EvidenceBundle, NormalizedLead, Usage

UNKNOWN = "unknown"
# evidence_sufficiency has no unknown choice: Uncertain maps to the conservative label (ADR-009 item 3).
UNCERTAIN_FALLBACK = "insufficient"
TIMEOUT_S = 30  # Total (docs/architecture.md §10). The SDK timeout is per HTTP operation.


def typesafe_model(model_id: str) -> Any:
    """The import is here, so the offline tests need no `research` extra. Reads TYPESAFE_API_KEY."""
    from strands.decisions.typesafe_decision_model import TypeSafeDecisionModel
    return TypeSafeDecisionModel(model_id=model_id)


class JevClassifier:
    def __init__(self, model_id: str = "jev-latest", decision_model: Any = None):
        self.model_id = model_id
        self._model = decision_model

    def classify(self, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet) -> ClassificationResult:
        fail = dict(provider=Provider.JEV, model_id=self.model_id, bundle=bundle, rubrics=rubrics)
        questions = {}
        for rid, rubric in rubrics.rubrics.items():
            choices = [c for c in rubric.choices if c != UNKNOWN]
            questions[rid] = {"question": question_text(rubric, choices), "choices": choices}
        try:
            model = self._model or typesafe_model(self.model_id)  # A missing key raises here: not_authorized.
            state = render_input(lead, bundle)
            result = run_with_deadline(lambda: model.ask(state, questions), TIMEOUT_S)
        except Exception as error:  # ADR-008: a provider failure is a status, not an exception.
            return failed_result(**fail, status=error_status(error), warning=scrub(f"{type(error).__name__}: {error}"))
        meta = result.metadata
        tokens = result.usage or {}
        usage = Usage(input_tokens=tokens.get("inputTokens"), output_tokens=tokens.get("outputTokens"),
                      latency_ms=meta.latency_ms)
        warnings, dims = [], {}
        for rid, rubric in rubrics.rubrics.items():
            answer = result.answers.get(rid)
            if isinstance(answer, str):
                dims[rid] = {"label": answer,
                             "provider_confidence": (meta.confidence or {}).get(rid),
                             "probabilities": (meta.probabilities or {}).get(rid)}
                continue
            # Uncertain (or a missing answer). Its distribution does not include the mapped label: drop it.
            label = UNKNOWN if UNKNOWN in rubric.choices else UNCERTAIN_FALLBACK
            warnings.append(f"{rid}: Jev answered {answer}; mapped to {label}")
            dims[rid] = {"label": label}
        try:
            assessments = Assessments.model_validate(dims)
        except ValidationError as error:
            return failed_result(**fail, status=ClassificationStatus.INVALID_OUTPUT, usage=usage,
                                 warning=f"Jev answer failed the contract: {error.error_count()} errors")
        return ClassificationResult(
            provider=Provider.JEV, model_id=self.model_id, model_version=meta.model_id,
            rubric_versions=rubrics.versions(), prompt_version=None, evidence_bundle_id=bundle.bundle_id,
            evidence_bundle_sha256=bundle.bundle_sha256, status=ClassificationStatus.OK,
            assessments=assessments, warnings=warnings, usage=usage)
