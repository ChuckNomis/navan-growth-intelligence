"""Bedrock classifier (ADR-009 item 1): one Strands structured-output call returns labels and citations."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from navan_growth.classification.interface import (
    RubricSet, error_status, failed_result, load_prompt, question_text, render_input, run_with_deadline,
)
from navan_growth.domain.enums import ClassificationStatus, Provider
from navan_growth.domain.schemas import Assessments, ClassificationResult, EvidenceBundle, NormalizedLead, Usage

PROMPT = Path(__file__).resolve().parents[3] / "prompts" / "classification.md"
# Without limits, a schema error made Strands retry with a growing context (81 calls on 2026-12-10).
LIMITS = {"turns": 3, "structured_output_attempts": 2, "total_tokens": 30000}
TIMEOUT_S = 30  # Total, retries included (docs/architecture.md §10).


def strands_agent(model_id: str, region: str) -> Callable[[str], Any]:
    """Build a Strands agent factory. The import is here, so the offline tests need no `research` extra."""
    from botocore.config import Config
    from strands import Agent
    from strands.models import BedrockModel

    config = Config(read_timeout=TIMEOUT_S, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"})

    def make(system_prompt: str):
        model = BedrockModel(model_id=model_id, region_name=region, boto_client_config=config,
                             temperature=0, max_tokens=2000)
        return Agent(model=model, system_prompt=system_prompt, callback_handler=None)
    return make


class BedrockClassifier:
    def __init__(self, model_id: str, region: str, agent_factory: Callable[[str], Any] | None = None):
        self.model_id = model_id
        self.region = region
        self._factory = agent_factory

    def classify(self, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet) -> ClassificationResult:
        version, system = load_prompt(PROMPT)
        system += "\n\nRubric questions (answer the field with the same name):\n\n" + "\n\n".join(
            f"[{rid}]\n{question_text(r)}" for rid, r in sorted(rubrics.rubrics.items()))
        fail = dict(provider=Provider.BEDROCK, model_id=self.model_id, bundle=bundle, rubrics=rubrics,
                    prompt_version=version)
        start = time.monotonic()
        try:
            factory = self._factory or strands_agent(self.model_id, self.region)  # In the try: ImportError is a status.
            agent, prompt = factory(system), render_input(lead, bundle)
            result = run_with_deadline(lambda: agent.invoke_async(
                prompt, structured_output_model=Assessments, limits=LIMITS), TIMEOUT_S)
        except Exception as error:  # ADR-008: a provider failure is a status, not an exception.
            return failed_result(**fail, status=error_status(error), warning=f"{type(error).__name__}: {error}")
        tokens = result.metrics.accumulated_usage
        usage = Usage(input_tokens=tokens.get("inputTokens"), output_tokens=tokens.get("outputTokens"),
                      latency_ms=int((time.monotonic() - start) * 1000))
        out = result.structured_output
        if str(result.stop_reason).startswith("limit_") or not isinstance(out, Assessments):
            return failed_result(**fail, status=ClassificationStatus.INVALID_OUTPUT, usage=usage,
                                 warning=f"no valid Assessments (stop_reason {result.stop_reason})")
        # ADR-009 item 5: verbal confidence is not a probability. Only Jev metadata fills these fields.
        warnings = []
        dims = {}
        for name in Assessments.model_fields:
            dim = getattr(out, name)
            if dim.provider_confidence is not None or dim.probabilities is not None:
                warnings.append(f"{name}: model-stated confidence or probabilities dropped")
            dims[name] = dim.model_copy(update={"provider_confidence": None, "probabilities": None})
        return ClassificationResult(
            provider=Provider.BEDROCK, model_id=self.model_id, model_version=None,
            rubric_versions=rubrics.versions(), prompt_version=version, evidence_bundle_id=bundle.bundle_id,
            evidence_bundle_sha256=bundle.bundle_sha256, status=ClassificationStatus.OK,
            assessments=Assessments(**dims), warnings=warnings, usage=usage)
