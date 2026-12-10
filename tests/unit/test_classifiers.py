"""Classifier adapters and factory, with test doubles (ADR-008, ADR-009). SYNTHETIC inputs. No network."""

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from navan_growth.classification.bedrock import BedrockClassifier
from navan_growth.classification.factory import classifiers
from navan_growth.classification.interface import load_rubrics, render_input, result_problems
from navan_growth.classification import jev as jev_module
from navan_growth.classification.jev import JevClassifier
from navan_growth.domain.enums import ClassificationStatus, ConflictMateriality, ProviderMode, ValidationStatus
from navan_growth.domain.schemas import Assessments, Conflict, EvidenceBundle, LeadSubmitEvent
from navan_growth.ingestion.entity_resolution import normalize

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "synthetic"
RUBRICS = load_rubrics(ROOT / "rubrics")
BUNDLE = EvidenceBundle.model_validate_json((FIX / "evidence_bundle.json").read_text(encoding="utf-8"))
LEAD = normalize([LeadSubmitEvent.model_validate_json((FIX / "lead_submit_event.json").read_text(encoding="utf-8"))])[0]
LABELS = {"gbv_band": "under_100k", "travel_intensity": "high", "growth": "growing", "support_complexity": "medium",
          "evidence_sufficiency": "partial", "misalignment_risk": "possible", "contradictions": "none_detected"}


class FakeAgent:
    def __init__(self, output=None, stop_reason="end_turn", error=None):
        self.output, self.stop_reason, self.error, self.calls = output, stop_reason, error, []

    def factory(self, system_prompt):
        self.calls.append({"system": system_prompt})
        return self

    async def invoke_async(self, prompt, structured_output_model, limits):
        self.calls[-1] |= {"prompt": prompt, "limits": limits}
        if self.error:
            raise self.error
        return SimpleNamespace(structured_output=self.output, stop_reason=self.stop_reason,
                               metrics=SimpleNamespace(accumulated_usage={"inputTokens": 100, "outputTokens": 20}))


def assessments(**extra) -> Assessments:
    return Assessments.model_validate({k: {"label": v, "evidence_ids": ["E1"] if k == "travel_intensity" else []}
                                       | extra for k, v in LABELS.items()})


def test_bedrock_ok_drops_verbal_confidence_and_passes_result_checks():
    agent = FakeAgent(assessments(provider_confidence=0.9))
    result = BedrockClassifier("synthetic-model", "us-east-1", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.OK
    assert result.prompt_version == "1.0"
    assert result.assessments.travel_intensity.evidence_ids == ["E1"]
    assert all(getattr(result.assessments, k).provider_confidence is None for k in LABELS)
    assert len(result.warnings) == len(LABELS)
    assert result.usage.input_tokens == 100 and result.usage.output_tokens == 20
    assert result_problems(result, LEAD, BUNDLE, RUBRICS) == []
    call = agent.calls[0]
    assert call["limits"] == {"turns": 3, "structured_output_attempts": 2, "total_tokens": 30000}
    assert all(f"[{rid}]" in call["system"] for rid in LABELS)


@pytest.mark.parametrize("agent, status", [
    (FakeAgent(None, stop_reason="limit_structured_output_attempts"), ClassificationStatus.INVALID_OUTPUT),
    (FakeAgent(error=RuntimeError("AccessDeniedException: no model access")), ClassificationStatus.NOT_AUTHORIZED),
    (FakeAgent(error=type("ReadTimeoutError", (Exception,), {})("slow")), ClassificationStatus.TIMEOUT),
    (FakeAgent(error=RuntimeError("boom")), ClassificationStatus.UNAVAILABLE),
    (FakeAgent(error=type("MaxTokensReachedException", (Exception,), {})("cut")), ClassificationStatus.INVALID_OUTPUT),
    (FakeAgent(error=type("NoCredentialsError", (Exception,), {})("none")), ClassificationStatus.NOT_AUTHORIZED),
])
def test_bedrock_failure_is_a_status_not_an_exception(agent, status):
    result = BedrockClassifier("synthetic-model", "us-east-1", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == status and result.assessments is None and result.warnings
    assert result.prompt_version == "1.0"  # A failed call still used the prompt (RunManifest check).


def test_input_has_no_supplied_tier_and_only_verified_evidence_and_conflicts():
    conflict = Conflict(evidence_ids=["E1", "E2"], field="headcount", materiality=ConflictMateriality.MATERIAL, reason="synthetic")
    draft = BUNDLE.model_copy(update={"conflicts": [conflict], "evidence": [
        BUNDLE.evidence[0], BUNDLE.evidence[1].model_copy(update={"validation_status": ValidationStatus.EXCERPT_MISMATCH})]})
    bundle = EvidenceBundle.model_validate_json(draft.model_copy(update={"bundle_sha256": draft.compute_sha256()})
                                                .model_dump_json())
    payload = json.loads(render_input(LEAD, bundle))
    assert "supplied_tier" not in payload["lead"]
    assert [e["evidence_id"] for e in payload["evidence_bundle"]["evidence"]] == ["E1"]
    assert payload["evidence_bundle"]["conflicts"] == []  # Its operand E2 is not verified.


def test_changed_bundle_reaches_no_provider():
    bundle = EvidenceBundle.model_validate_json(BUNDLE.model_dump_json())
    bundle.evidence.append(bundle.evidence[0].model_copy(update={"evidence_id": "E9"}))  # After the digest.
    agent, jev = FakeAgent(assessments()), FakeJev(LABELS)
    assert BedrockClassifier("m", "r", agent.factory).classify(LEAD, bundle, RUBRICS).status != ClassificationStatus.OK
    assert JevClassifier("jev-latest", jev).classify(LEAD, bundle, RUBRICS).status != ClassificationStatus.OK
    assert "prompt" not in agent.calls[0] and jev.questions == {}


def test_both_providers_get_the_same_state():
    agent, jev = FakeAgent(assessments()), FakeJev(LABELS)
    BedrockClassifier("m", "r", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
    JevClassifier("jev-latest", jev).classify(LEAD, BUNDLE, RUBRICS)
    assert agent.calls[0]["prompt"] == jev.state


@dataclass
class Uncertain:  # Stands in for strands.decisions.types.Uncertain.
    reason: str | None = None


@dataclass
class FakeJev:
    answers: dict
    probabilities: dict = field(default_factory=dict)
    error: Exception | None = None
    questions: dict = field(default_factory=dict)

    delay: float = 0
    state: str | None = None

    async def ask(self, state, questions):
        self.questions, self.state = questions, state
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(answers=self.answers, usage=None, metadata=SimpleNamespace(
            latency_ms=42, model_id="jev-synthetic", probabilities=self.probabilities,
            confidence={k: max(v.values()) for k, v in self.probabilities.items()}))


def test_jev_maps_uncertain_and_keeps_probabilities():
    answers = LABELS | {"growth": Uncertain("low confidence"), "evidence_sufficiency": Uncertain()}
    probs = {"travel_intensity": {"low": 0.1, "medium": 0.2, "high": 0.7}}
    fake = FakeJev(answers, probs)
    result = JevClassifier("jev-latest", fake).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.OK
    a = result.assessments
    assert a.growth.label == "unknown" and a.evidence_sufficiency.label == "insufficient"
    assert a.travel_intensity.provider_confidence == 0.7 and a.travel_intensity.probabilities["high"] == 0.7
    assert a.cited_ids() == []  # Jev gives no citations. None are invented.
    assert result.model_version == "jev-synthetic" and result.usage.latency_ms == 42
    assert len(result.warnings) == 2
    assert all("unknown" not in q["choices"] for q in fake.questions.values())
    assert "unknown:" not in fake.questions["growth"]["question"]
    assert result_problems(result, LEAD, BUNDLE, RUBRICS) == []


def test_jev_missing_key_is_not_authorized():
    fake = FakeJev({}, error=ValueError("TypeSafeDecisionModel requires an API key: set TYPESAFE_API_KEY"))
    result = JevClassifier("jev-latest", fake).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.NOT_AUTHORIZED and result.prompt_version is None


def test_jev_total_deadline_is_a_timeout(monkeypatch):
    monkeypatch.setattr(jev_module, "TIMEOUT_S", 0.05)
    result = JevClassifier("jev-latest", FakeJev(LABELS, delay=5)).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.TIMEOUT


def test_classify_works_inside_a_running_event_loop():
    async def caller():
        return JevClassifier("jev-latest", FakeJev(LABELS)).classify(LEAD, BUNDLE, RUBRICS)
    assert asyncio.run(caller()).status == ClassificationStatus.OK


def test_jev_label_outside_contract_is_invalid_output():
    result = JevClassifier("jev-latest", FakeJev(LABELS | {"growth": "explosive"})).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.INVALID_OUTPUT


def test_factory_modes(monkeypatch):
    monkeypatch.setenv("BEDROCK_MODEL_ID", "synthetic-model")
    auth, shadow = classifiers(ProviderMode.SHADOW)
    assert isinstance(auth, BedrockClassifier) and isinstance(shadow, JevClassifier)
    assert classifiers(ProviderMode.BEDROCK)[1] is None
    assert isinstance(classifiers(ProviderMode.JEV)[0], JevClassifier)
    monkeypatch.delenv("BEDROCK_MODEL_ID")
    with pytest.raises(ValueError):
        classifiers(ProviderMode.BEDROCK)
