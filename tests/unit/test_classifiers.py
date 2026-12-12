"""Classifier adapters and factory, with test doubles (ADR-008, ADR-009). SYNTHETIC inputs. No network."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from navan_growth.classification.model import ModelClassifier
from navan_growth.classification.factory import classifiers
from navan_growth.classification.interface import current_roles, load_rubrics, render_input, result_problems
from navan_growth.classification import jev as jev_module
from navan_growth.classification.jev import JevClassifier
from navan_growth.domain.enums import ClassificationStatus, ConflictMateriality, EntityScope, EvidenceType, Freshness, Provider, ProviderMode, ValidationStatus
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
    return Assessments.model_validate({k: {"label": v, "evidence_ids": ["E1"] if k in ("travel_intensity", "growth") else []}
                                       | extra for k, v in LABELS.items()})


def test_bedrock_ok_drops_verbal_confidence_and_passes_result_checks():
    agent = FakeAgent(assessments(provider_confidence=0.9))
    result = ModelClassifier(Provider.BEDROCK, "synthetic-model", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
    assert result.status == ClassificationStatus.OK
    assert result.prompt_version == "1.0"
    assert result.assessments.travel_intensity.evidence_ids == ["E1"]
    assert all(getattr(result.assessments, k).provider_confidence is None for k in LABELS)
    assert len(result.warnings) == len(LABELS)
    assert result.usage.input_tokens == 100 and result.usage.output_tokens == 20
    assert result_problems(result, LEAD, BUNDLE, RUBRICS) == []
    call = agent.calls[0]
    assert call["limits"] == {"turns": 3, "structured_output_attempts": 2, "total_tokens": 100_000}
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
    result = ModelClassifier(Provider.BEDROCK, "synthetic-model", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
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
    assert ModelClassifier(Provider.BEDROCK, "m", agent.factory).classify(LEAD, bundle, RUBRICS).status != ClassificationStatus.OK
    assert JevClassifier("jev-latest", jev).classify(LEAD, bundle, RUBRICS).status != ClassificationStatus.OK
    assert "prompt" not in agent.calls[0] and jev.questions == {}


def test_both_providers_get_the_same_state():
    agent, jev = FakeAgent(assessments()), FakeJev(LABELS)
    ModelClassifier(Provider.BEDROCK, "m", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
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
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
    auth, shadow = classifiers(ProviderMode.SHADOW)
    assert isinstance(auth, ModelClassifier) and isinstance(shadow, JevClassifier) and auth.provider == Provider.BEDROCK
    assert classifiers(ProviderMode.BEDROCK)[1] is None
    assert isinstance(classifiers(ProviderMode.JEV)[0], JevClassifier)
    monkeypatch.delenv("BEDROCK_MODEL_ID")
    with pytest.raises(ValueError):
        classifiers(ProviderMode.BEDROCK)


def test_shadow_uses_the_model_provider_openai(monkeypatch):
    """ADR-016. SYNTHETIC: no model call."""
    monkeypatch.setenv("MODEL_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_MODEL_ID", raising=False)
    with pytest.raises(ValueError, match="OPENAI_MODEL_ID"):
        classifiers(ProviderMode.SHADOW)
    monkeypatch.setenv("OPENAI_MODEL_ID", "synthetic-openai-model")
    auth, shadow = classifiers(ProviderMode.SHADOW)
    assert (auth.provider, auth.model_id) == (Provider.OPENAI, "synthetic-openai-model")
    assert classifiers(ProviderMode.OPENAI)[0].provider == Provider.OPENAI and classifiers(ProviderMode.OPENAI)[1] is None


def test_a_provider_error_never_writes_the_key(monkeypatch):
    """Codex review of ADR-016. SYNTHETIC key; no model call."""
    key = "sk-SYNTHETIC-0123456789abcdef"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    agent = FakeAgent(error=type("AuthenticationError", (Exception,), {})(f"Incorrect API key provided: {key}"))
    result = ModelClassifier(Provider.OPENAI, "m", agent.factory).classify(LEAD, BUNDLE, RUBRICS)
    assert key not in result.model_dump_json() and "[secret]" in result.model_dump_json()


def test_evidence_of_unknown_scope_is_neither_shown_nor_citable():
    """SYNTHETIC: E1 is about another company (ADR-017). It stays in the bundle for the audit only."""
    draft = BUNDLE.model_copy(update={"evidence": [BUNDLE.evidence[0].model_copy(update={"scope": EntityScope.UNKNOWN}),
                                                   *BUNDLE.evidence[1:]]})
    bundle = EvidenceBundle.model_validate_json(draft.model_copy(update={"bundle_sha256": draft.compute_sha256()})
                                                .model_dump_json())
    assert "E1" not in [e["evidence_id"] for e in json.loads(render_input(LEAD, bundle))["evidence_bundle"]["evidence"]]
    result = ModelClassifier(Provider.BEDROCK, "m", FakeAgent(assessments()).factory).classify(LEAD, bundle, RUBRICS)
    assert result_problems(result, LEAD, bundle, RUBRICS) == ["evidence of unknown scope cited: ['E1']"]


def test_a_live_job_page_reaches_the_classifier_as_observed_open_and_the_digest_stays():
    """ADR-019. SYNTHETIC: E2 is from https://example.com/careers with no publication date."""
    draft = BUNDLE.model_copy(update={"evidence": [BUNDLE.evidence[0],
                                                   BUNDLE.evidence[1].model_copy(update={"evidence_type": EvidenceType.HIRING})]})
    bundle = EvidenceBundle.model_validate_json(draft.model_copy(update={"bundle_sha256": draft.compute_sha256()})
                                                .model_dump_json())
    shown = {e["evidence_id"]: e for e in json.loads(render_input(LEAD, bundle))["evidence_bundle"]["evidence"]}
    assert shown["E2"]["observed_open_on"] == bundle.evidence[1].retrieved_at.date().isoformat()
    assert shown["E2"]["published_at"] is None and shown["E2"]["freshness"] == "unknown"  # Not a publication date.
    assert "observed_open_on" not in shown["E1"]
    bundle.verify_sha256()  # The stored items do not change.


@pytest.mark.parametrize("roles, cite, label", [
    (2, ["E2", "E3"], "unknown"),        # P-007: growing on two roles only.
    (3, ["E2", "E3"], "growing"),        # The code count is 3: the rule is met.
    (2, ["E1", "E2"], "growing"),        # Other current evidence is cited: the model's judgment stands.
    (2, ["E9", "E2"], "unknown"),        # P-007: the other item has no date, so it does not count.
    (2, [], "unknown"),                  # Growing with no evidence.
])
def test_growing_on_open_roles_alone_needs_three_current_roles(roles, cite, label):
    """ADR-020. SYNTHETIC: current roles from https://example.com/careers; E1 (current) and E9 (undated) are not hiring items."""
    base = BUNDLE.evidence[1].model_copy(update={"evidence_type": EvidenceType.HIRING})
    first = BUNDLE.evidence[0].model_copy(update={"freshness": Freshness.CURRENT, "published_at": BUNDLE.evidence[0].retrieved_at.date()})
    undated = BUNDLE.evidence[0].model_copy(update={"evidence_id": "E9", "freshness": Freshness.UNKNOWN, "published_at": None})
    items = [first, undated] + [base.model_copy(update={"evidence_id": f"E{i + 2}", "excerpt": f"Role {i}\nLondon"})
                                for i in range(roles)]
    draft = BUNDLE.model_copy(update={"evidence": items})
    bundle = EvidenceBundle.model_validate_json(draft.model_copy(update={"bundle_sha256": draft.compute_sha256()})
                                                .model_dump_json())
    out = Assessments.model_validate({k: {"label": v, "evidence_ids": cite if k == "growth" else []} for k, v in LABELS.items()})
    result = ModelClassifier(Provider.OPENAI, "synthetic-model", FakeAgent(out).factory).classify(LEAD, bundle, RUBRICS)
    assert result.status == ClassificationStatus.OK and result.assessments.growth.label == label
    assert result.assessments.travel_intensity.label == "high"  # The other labels stay.
    assert any("distinct current roles" in w for w in result.warnings) == (label == "unknown")
    assert result_problems(result, LEAD, bundle, RUBRICS) == []


def test_two_copies_of_a_careers_page_do_not_double_the_roles():
    """Codex review of ADR-022. SYNTHETIC: the same two roles on both hosts, with another first line. Page 2 is not a copy."""
    base = BUNDLE.evidence[1].model_copy(update={"evidence_type": EvidenceType.HIRING})
    apex, www = "https://example.com/careers", "https://www.example.com/careers"
    rows = [("E2", apex, "Engineer\nUK"), ("E3", apex, "Designer\nUK"), ("E4", www, "### Engineer UK"), ("E5", www, "### Designer UK")]
    items = [base.model_copy(update={"evidence_id": i, "source_url": u, "excerpt": x}) for i, u, x in rows]
    assert current_roles(items, LEAD) == {"distinct_current_roles": 2, "evidence_ids": ["E2", "E3"]}
    page_2 = base.model_copy(update={"evidence_id": "E6", "source_url": www + "?page=2", "excerpt": "Analyst\nUK"})
    assert current_roles(items + [page_2], LEAD)["distinct_current_roles"] == 3


def test_the_classifier_gets_the_code_count_of_distinct_current_roles():
    """ADR-020. SYNTHETIC: roles from https://example.com/careers. A repeated title counts once (E3). These do not
    count: a stale, an unverified, a parent's or a closed role, a hiring sentence, a page that is not a job page."""
    base = BUNDLE.evidence[1].model_copy(update={"evidence_type": EvidenceType.HIRING})
    roles = [("E2", "Senior Engineer\nLocation\nLondon", {}), ("E3", "senior  engineer\nBoston", {}),
             ("E4", "Product Manager\nBoston", {"freshness": Freshness.CURRENT, "published_at": base.retrieved_at.date()}),
             ("E5", "Data Analyst\nParis", {"freshness": Freshness.STALE, "published_at": date(2024, 1, 1)}),
             ("E6", "Designer\nLondon", {"validation_status": ValidationStatus.EXCERPT_MISMATCH}),
             ("E7", "Recruiter\nLondon", {"scope": EntityScope.PARENT}),
             ("E8", "Office Manager\nLondon - closed", {"freshness": Freshness.CURRENT, "published_at": base.retrieved_at.date()}),
             ("E9", "We are always looking for talented people to join our team.", {}),
             ("E10", "Join our talent community and get vacancy alerts", {"source_url": "https://example.com/blog/hiring"}),
             ("E11", "   \nCFO, London", {})]
    items = [BUNDLE.evidence[0]] + [base.model_copy(update={"evidence_id": i, "excerpt": x} | u) for i, x, u in roles]
    draft = BUNDLE.model_copy(update={"evidence": items})
    bundle = EvidenceBundle.model_validate_json(draft.model_copy(update={"bundle_sha256": draft.compute_sha256()})
                                                .model_dump_json())
    hiring = json.loads(render_input(LEAD, bundle))["evidence_bundle"]["current_hiring"]
    assert hiring == {"distinct_current_roles": 3, "evidence_ids": ["E2", "E4", "E11"]}


def test_one_role_with_two_wordings_on_two_pages_counts_once():
    """ADR-025, P-007 in run 20261212T101219Z. SYNTHETIC: two titles of one page stay separate."""
    base = BUNDLE.evidence[1].model_copy(update={"evidence_type": EvidenceType.HIRING})
    careers, board = "https://example.com/careers", "https://jobs.ashbyhq.com/example"
    rows = [("E2", board, "Corporate Counsel Legal • London"), ("E3", careers, "## Corporate Counsel\nHybrid"),
            ("E4", careers, "Software Engineer\nUK"), ("E5", careers, "Software Engineer - Strategy\nUK"),
            ("E6", board, "Software Engineering Manager\nUK")]
    items = [base.model_copy(update={"evidence_id": i, "source_url": u, "excerpt": x}) for i, u, x in rows]
    assert current_roles(items, LEAD) == {"distinct_current_roles": 4, "evidence_ids": ["E3", "E4", "E5", "E6"]}
