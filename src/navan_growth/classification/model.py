"""The model classifier (ADR-009 item 1, ADR-016): one Strands structured-output call returns labels and citations.
The model is OpenAI or Bedrock (navan_growth.llm)."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from navan_growth.classification.interface import (
    RubricSet, error_status, failed_result, growth_problem, load_prompt, question_text, render_input, run_with_deadline,
    scrub,
)
from navan_growth.domain.enums import ClassificationStatus, Growth, Provider
from navan_growth.domain.schemas import Assessments, ClassificationResult, EvidenceBundle, NormalizedLead, Usage
from navan_growth.llm import strands_model

PROMPT = Path(__file__).resolve().parents[3] / "prompts" / "classification.md"
# Without limits, a schema error made Strands retry with a growing context (81 calls on 2026-12-10).
LIMITS = {"turns": 3, "structured_output_attempts": 2, "total_tokens": 100_000}  # 30,000 failed on an 86-item bundle (run 20261211T113104Z).
TIMEOUT_S = 30  # Total, retries included (docs/architecture.md §10).
# ADR-017: the classifier is the judgment step, so it reasons (OpenAI only; Bedrock ignores it). Low effort bounds the time.
CLASSIFY_EFFORT = "low"
REASONING_TIMEOUT_S = 60


def strands_agent(provider: Provider, model_id: str, reasoning_effort: str | None = None,
                  timeout_s: float = TIMEOUT_S, max_tokens: int = 2000) -> Callable[[str], Any]:
    """Build a Strands agent factory. The import is here, so the offline tests need no `research` extra."""
    from strands import Agent

    def make(system_prompt: str):
        model = strands_model(provider, model_id, timeout_s, max_tokens=max_tokens, reasoning_effort=reasoning_effort)
        return Agent(model=model, system_prompt=system_prompt, callback_handler=None)
    return make


class ModelClassifier:
    def __init__(self, provider: Provider, model_id: str, agent_factory: Callable[[str], Any] | None = None):
        self.provider = provider
        self.model_id = model_id
        self._factory = agent_factory

    def classify(self, lead: NormalizedLead, bundle: EvidenceBundle, rubrics: RubricSet) -> ClassificationResult:
        version, system = load_prompt(PROMPT)
        system += "\n\nRubric questions (answer the field with the same name):\n\n" + "\n\n".join(
            f"[{rid}]\n{question_text(r)}" for rid, r in sorted(rubrics.rubrics.items()))
        fail = dict(provider=self.provider, model_id=self.model_id, bundle=bundle, rubrics=rubrics,
                    prompt_version=version)
        start = time.monotonic()
        try:
            # Reasoning takes longer: OpenAI gets the longer deadline (ADR-017).
            timeout = REASONING_TIMEOUT_S if self.provider == Provider.OPENAI else TIMEOUT_S
            factory = self._factory or strands_agent(self.provider, self.model_id, CLASSIFY_EFFORT, timeout)  # In the try: ImportError is a status.
            agent, prompt = factory(system), render_input(lead, bundle)
            result = run_with_deadline(lambda: agent.invoke_async(
                prompt, structured_output_model=Assessments, limits=LIMITS), timeout)
        except Exception as error:  # ADR-008: a provider failure is a status, not an exception.
            return failed_result(**fail, status=error_status(error), warning=scrub(f"{type(error).__name__}: {error}"))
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
        if problem := growth_problem(out, lead, bundle):  # One label abstains; the other labels stay (ADR-020).
            warnings.append(problem)
            dims["growth"] = dims["growth"].model_copy(update={
                "label": Growth.UNKNOWN, "uncertainty": dims["growth"].uncertainty + [problem]})
        return ClassificationResult(
            provider=self.provider, model_id=self.model_id, model_version=None,
            rubric_versions=rubrics.versions(), prompt_version=version, evidence_bundle_id=bundle.bundle_id,
            evidence_bundle_sha256=bundle.bundle_sha256, status=ClassificationStatus.OK,
            assessments=Assessments(**dims), warnings=warnings, usage=usage)
