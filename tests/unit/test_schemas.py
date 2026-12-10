"""Contract tests (MASTER_PLAN §7). Offline. The fixtures are synthetic."""

import json
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from navan_growth.classification.interface import load_rubrics
from navan_growth.domain import enums, schemas as s

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "synthetic"

FIXTURE_MODELS = {
    "lead_submit_event.json": s.LeadSubmitEvent,
    "evidence_bundle.json": s.EvidenceBundle,
    "classification_result_bedrock.json": s.ClassificationResult,
    "classification_result_jev_blocked.json": s.ClassificationResult,
    "routing_decision.json": s.RoutingDecision,
    "post_signup_event.json": s.PostSignupEvent,
    "decision_revision.json": s.DecisionRevision,
    "run_manifest.json": s.RunManifest,
}


def raw(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load(name: str):
    return FIXTURE_MODELS[name].model_validate_json((FIXTURES / name).read_text(encoding="utf-8"))


def with_digest(data: dict) -> dict:
    """Recompute bundle_sha256, so a test fails on its own rule and not on the digest."""
    import hashlib

    payload = {k: v for k, v in data.items() if k != "bundle_sha256"}
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return data | {"bundle_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def rejects_with(model: type[BaseModel], data: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        model.model_validate_json(json.dumps(data))


def rejects(model: type[BaseModel], data: dict, **changes) -> None:
    with pytest.raises(ValidationError):
        model.model_validate_json(json.dumps(data | changes))


@pytest.mark.parametrize("name", sorted(FIXTURE_MODELS))
def test_fixture_validates_and_round_trips(name):
    model = load(name)
    again = type(model).model_validate_json(model.model_dump_json())
    assert again == model


def test_fixture_chain_is_consistent():
    bundle = load("evidence_bundle.json")
    decision = load("routing_decision.json")
    for result in (load("classification_result_bedrock.json"), load("classification_result_jev_blocked.json")):
        assert result.evidence_bundle_sha256 == bundle.bundle_sha256  # Same frozen evidence for both providers.
    assert not bundle.unknown_ids(load("classification_result_bedrock.json").assessments.cited_ids())
    assert not bundle.unknown_ids(decision.supporting_evidence_ids)
    assert load("decision_revision.json").previous_decision_id == decision.decision_id


def test_every_model_exports_json_schema():
    bases = (s.StrictModel, s.ModelOutputModel)
    models = [m for m in vars(s).values() if isinstance(m, type) and issubclass(m, bases) and m not in bases]
    for model in models:
        if model is s.DimensionAssessment:
            continue  # Generic. Exported through Assessments.
        assert model.model_json_schema()["type"] == "object"


# Temporal isolation and missing values -------------------------------------


def test_lead_rejects_post_signup_field():
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), navan_travel_activity_30d_post_signup="6 travelers")


def test_missing_stays_none_not_zero():
    lead = load("lead_submit_event.json")
    assert lead.estimated_employee_count is None
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), estimated_employee_count=-1)
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), entered_gbv_usd="-1.00")


def test_money_is_exact_decimal_with_cents():
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), entered_gbv_usd="92000.555")
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), entered_gbv_usd="$92,000")  # The CSV parser cleans this.
    assert str(load("lead_submit_event.json").entered_gbv_usd) == "92000.00"


@pytest.mark.parametrize("ts", ["2026-12-10T09:00:00", "2026-12-10T11:00:00+02:00"])
def test_timestamps_must_be_utc(ts):
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), submitted_at=ts)


@pytest.mark.parametrize("domain", ["Example.com", "https://example.com", "example", "exa mple.com",
                                    "-example.com", "example-.com"])
def test_domain_must_be_canonical(domain):
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), company_domain=domain)


# Baseline ------------------------------------------------------------------


def test_baseline_discrepancy_flag_must_match_tiers():
    base = dict(computed_tier=3, provisional=False, reason_codes=[], supplied_tier=3, tier_discrepancy=False, policy_version="1.2")
    s.BaselineDecision.model_validate_json(json.dumps(base))
    rejects(s.BaselineDecision, base, supplied_tier=2)
    s.BaselineDecision.model_validate_json(json.dumps(base | {"supplied_tier": 2, "tier_discrepancy": True, "reason_codes": ["TIER_DISCREPANCY"]}))
    s.BaselineDecision.model_validate_json(json.dumps(base | {"supplied_tier": None}))


# Evidence ------------------------------------------------------------------


def test_model_cannot_author_url_or_dates():
    obs = dict(source_id="S1", evidence_type="headcount", observation="o", supporting_excerpt="x", scope="entity")
    s.ExtractedObservation.model_validate_json(json.dumps(obs))
    rejects(s.ExtractedObservation, obs, url="https://example.com")
    rejects(s.ExtractedObservation, obs, retrieved_at="2026-12-10T00:00:00Z")


def test_unknown_publication_date_cannot_be_current():
    bundle = raw("evidence_bundle.json")
    item = bundle["evidence"][1] | {"freshness": "current"}
    rejects(s.Evidence, item)


def test_value_range_keeps_order():
    rejects(s.ValueRange, {"low": "200", "high": "50", "unit": "employees"})


def test_bundle_rejects_duplicate_ids_and_unknown_conflict_ids():
    bundle = raw("evidence_bundle.json")
    rejects_with(s.EvidenceBundle, with_digest(bundle | {"evidence": [bundle["evidence"][0]] * 2}), "duplicates")
    conflict = {"evidence_ids": ["E1", "E9"], "field": "headcount", "materiality": "material", "reason": "scope"}
    rejects_with(s.EvidenceBundle, with_digest(bundle | {"conflicts": [conflict]}), "unknown evidence IDs")


def test_bundle_rejects_evidence_after_as_of():
    rejects_with(s.EvidenceBundle, with_digest(raw("evidence_bundle.json") | {"as_of": "2026-12-10T09:00:00Z"}), "after the bundle as_of")


def test_unknown_ids_finds_invented_citations():
    assert load("evidence_bundle.json").unknown_ids(["E1", "E7"]) == {"E7"}


def test_retrieved_document_needs_hash():
    doc = dict(source_id="S1", url="https://example.com", title=None, source_type="official_site", publisher=None,
               retrieved_at="2026-12-10T09:02:00Z", published_at=None, scope="entity", content_sha256=None,
               artifact_ref=None, retrieval_status="ok")
    rejects(s.SourceDocument, doc)
    s.SourceDocument.model_validate_json(json.dumps(doc | {"retrieval_status": "failed"}))
    rejects(s.SourceDocument, doc, url="http://example.com", retrieval_status="failed")


# Classification ------------------------------------------------------------


def test_classifier_cannot_return_a_tier_or_off_rubric_label():
    result = raw("classification_result_bedrock.json")
    rejects(s.ClassificationResult, result, recommended_tier=1)
    bad = json.loads(json.dumps(result))
    bad["assessments"]["travel_intensity"]["label"] = "very_high"
    rejects(s.ClassificationResult, bad)


def test_assessments_required_only_when_ok():
    rejects(s.ClassificationResult, raw("classification_result_bedrock.json"), status="timeout")
    rejects(s.ClassificationResult, raw("classification_result_jev_blocked.json"), status="ok")


def test_probabilities_must_sum_to_one_and_include_label():
    ok = {"label": "high", "probabilities": {"high": 0.7, "medium": 0.3}}
    s.DimensionAssessment[enums.TravelIntensity].model_validate_json(json.dumps(ok))
    for bad in ({"high": 0.7, "medium": 0.2}, {"medium": 1.0}, {"high": 0.5, "extreme": 0.5}):
        rejects(s.DimensionAssessment[enums.TravelIntensity], ok, probabilities=bad)


# Routing and revision ------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"tier_action": "upgrade"},  # Upgrade with the same tier.
        {"recommended_tier": 2},  # Keep with a different tier.
        {"tier_action": "upgrade", "recommended_tier": 2},  # Upgrade without human approval.
        {"potential_tier": 3},  # Potential tier not higher.
        {"potential_tier": 1, "recommended_tier": 1, "tier_action": "upgrade", "needs_human_approval": True},
        {"supporting_evidence_ids": ["E1", "E1"]},
        {"rule_ids": []},
        {"reason_codes": ["MADE_UP_CODE"]},
        # A tier change without its timestamp (the revision cooldown needs it).
        {"tier_action": "upgrade", "recommended_tier": 2, "needs_human_approval": True},
        {"last_tier_change_at": "2026-12-11T00:00:00Z"},  # After decided_at.
    ],
)
def test_routing_decision_rejects_inconsistent_fields(changes):
    rejects(s.RoutingDecision, raw("routing_decision.json"), **changes)


def test_upgrade_with_approval_is_valid():
    s.RoutingDecision.model_validate_json(
        json.dumps(raw("routing_decision.json") | {"tier_action": "upgrade", "recommended_tier": 2, "needs_human_approval": True,
                                                    "last_tier_change_at": "2026-12-10T09:06:00Z"})
    )


def test_post_signup_window_and_growth():
    event = raw("post_signup_event.json")
    rejects(s.PostSignupEvent, event, window_end="2026-12-09T00:00:00Z")
    rejects(s.PostSignupEvent, event, growth_pct="-101")
    zero = s.PostSignupEvent.model_validate_json(json.dumps(event | {"travelers": 0, "bookings": 0}))
    unknown = s.PostSignupEvent.model_validate_json(json.dumps(event | {"travelers": None, "bookings": None}))
    assert zero.travelers == 0 and unknown.travelers is None


def test_revision_links_to_previous_version():
    rev = raw("decision_revision.json")
    rejects(s.DecisionRevision, rev, previous_version=2)
    rejects(s.DecisionRevision, rev, changed_fields=[])
    rejects(s.DecisionRevision, rev, action="none")  # "none" only when no record exists.
    s.DecisionRevision.model_validate_json(
        json.dumps(rev | {"action": "none", "post_signup_event_id": None, "new_decision": None, "changed_fields": [],
                          "follow_up_changed": False, "reason_codes": [], "rule_ids": ["P01_NO_ACTIVITY_RECORD"]})
    )


def test_manifest_records_versions_and_block_reasons():
    rejects(s.RunManifest, raw("run_manifest.json"), versions={"schema": "1.0"})
    rejects(s.RunManifest, raw("run_manifest.json"), blocked_reasons=[])


# Contracts agree with the versioned YAML -----------------------------------

RUBRIC_ENUMS = {
    "gbv_band": enums.GbvBand,
    "travel_intensity": enums.TravelIntensity,
    "growth": enums.Growth,
    "support_complexity": enums.SupportComplexity,
    "evidence_sufficiency": enums.EvidenceSufficiency,
    "misalignment_risk": enums.MisalignmentRisk,
    "contradictions": enums.Contradictions,
}


def test_rubric_choices_match_enums():
    rubrics = load_rubrics(ROOT / "rubrics").rubrics
    assert set(rubrics) == set(RUBRIC_ENUMS) == set(s.Assessments.model_fields)
    for rid, enum in RUBRIC_ENUMS.items():
        assert set(rubrics[rid].choices) == {e.value for e in enum}, rid


def test_source_quality_matches_enums():
    sq = yaml.safe_load((ROOT / "rubrics" / "source_quality.yaml").read_text(encoding="utf-8"))
    assert set(sq["reliability"]) == {e.value for e in enums.Reliability}
    assert set(sq["inference_strength"]) == {e.value for e in enums.InferenceStrength}
    assert set(sq["freshness_days"]) <= {e.value for e in enums.EvidenceType}


def test_policy_values_match_enums():
    text = (ROOT / "policies" / "routing_policy.yaml").read_text(encoding="utf-8")
    policy = yaml.safe_load(text)
    rules = policy["initial_rules"] + policy["revision_rules"]
    codes = {c for r in rules + policy["modifiers"] + policy["revision_modifiers"]
             for c in r.get("reason_codes", []) + r.get("add_reason_codes", [])}
    assert codes <= {e.value for e in enums.ReasonCode}
    for r in policy["initial_rules"]:
        enums.TierAction(r["tier_action"])
        enums.FollowUpPriority(r["follow_up"]["priority"])
        if r["follow_up"]["action"] != "default_follow_up_by_tier":
            enums.FollowUpAction(r["follow_up"]["action"])
    for action in policy["default_follow_up_by_tier"].values():
        enums.FollowUpAction(action)


def test_eval_manifest_matches_repository():
    import csv
    import hashlib

    manifest = json.loads((ROOT / "evaluations" / "datasets" / "manifest.json").read_text(encoding="utf-8"))
    csv_path = ROOT / manifest["dataset"]["path"]
    assert hashlib.sha256(csv_path.read_bytes()).hexdigest() == manifest["dataset"]["sha256"]

    split_path = ROOT / manifest["split"]["path"]
    assert hashlib.sha256(split_path.read_bytes()).hexdigest() == manifest["split"]["sha256"]
    split = yaml.safe_load(split_path.read_text(encoding="utf-8"))
    assert split["version"] == manifest["split"]["version"]
    assert len(split["assignments"]) == manifest["dataset"]["rows"]

    versions = manifest["versions_under_test"]
    policy = yaml.safe_load((ROOT / "policies" / "routing_policy.yaml").read_text(encoding="utf-8"))
    assert versions["routing_policy"] == policy["version"]
    assert versions["schema"] == s.SCHEMA_VERSION
    rubric_files = {p.stem for p in (ROOT / "rubrics").glob("*.yaml")}
    assert set(versions["rubrics"]) == rubric_files  # No rubric left out.
    for rid, version in versions["rubrics"].items():
        rubric = yaml.safe_load((ROOT / "rubrics" / f"{rid}.yaml").read_text(encoding="utf-8"))
        assert rubric["version"] == version, rid

    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = [{k.strip(): v for k, v in row.items()} for row in csv.DictReader(f)]
    with_activity = sorted(r["scenario_id"] for r in rows if r["navan_travel_activity_30d_post_signup"].strip())
    assert manifest["experiments"]["D_post_signup_replay"]["scenarios"] == with_activity
    assert sorted(split["assignments"]) == sorted(r["scenario_id"] for r in rows)


# Codex review of Phase 2 -----------------------------------------------------


def test_no_future_publication_or_estimate_dates():
    item = raw("evidence_bundle.json")["evidence"][0] | {"published_at": "2027-12-01"}
    rejects(s.Evidence, item)
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), estimate_as_of="2027-12-01")
    rejects(s.LeadSubmitEvent, raw("lead_submit_event.json"), submitted_at="2026-12-10T10:00:00Z")


def test_bundle_hash_detects_changed_content():
    bundle = load("evidence_bundle.json")
    assert bundle.compute_sha256() == bundle.bundle_sha256
    data = raw("evidence_bundle.json")
    rejects(s.EvidenceBundle, data, missing_fields=[])  # Content changed, digest kept.
    bundle.evidence.clear()  # Nested lists stay mutable; verify_sha256 catches it.
    with pytest.raises(ValueError):
        bundle.verify_sha256()


def revised_decision(**changes) -> dict:
    return raw("decision_revision.json")["new_decision"] | changes


def test_revision_compares_with_prior_approved_tier():
    # Baseline T3, approved upgrade to T2 earlier. A follow-up-only revision keeps T2.
    s.RoutingDecision.model_validate_json(json.dumps(revised_decision(prior_approved_tier=2, recommended_tier=2, potential_tier=1)))
    rejects(s.RoutingDecision, revised_decision(prior_approved_tier=2, recommended_tier=3, potential_tier=None))
    rejects(s.RoutingDecision, raw("routing_decision.json"), prior_approved_tier=3)  # Version 1 has no prior.
    rejects(s.RoutingDecision, revised_decision(prior_approved_tier=None))


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "upgrade"},  # new_decision keeps the tier.
        {"action": "upgrade", "new_decision": None, "changed_fields": [], "follow_up_changed": False},
        {"action": "review"},  # No approval and tier action keep.
        {"follow_up_changed": False},
        {"changed_fields": ["potential_tier"]},  # follow_up_changed is true.
    ],
)
def test_revision_action_must_match_its_effect(changes):
    rejects(s.DecisionRevision, raw("decision_revision.json"), **changes)


def test_p01_cannot_change_the_decision():
    rejects(s.DecisionRevision, raw("decision_revision.json"), action="none", post_signup_event_id=None)


def test_p02_review_with_approval_is_valid():
    nd = revised_decision(tier_action="review", needs_human_approval=True, rule_ids=["P02_QUALIFIED_GBV_CROSSING"])
    s.DecisionRevision.model_validate_json(json.dumps(raw("decision_revision.json") | {"action": "review", "new_decision": nd}))


def test_manifest_records_versions_of_stages_that_ran():
    versions = raw("run_manifest.json")["versions"]
    for key in ("model.bedrock", "prompt.classification", "rubric.growth"):
        rejects(s.RunManifest, raw("run_manifest.json"), versions={k: v for k, v in versions.items() if k != key})


def test_rubric_loader_fails_on_incomplete_directory(tmp_path):
    with pytest.raises(ValueError):
        load_rubrics(tmp_path)


# Pre-route check ---------------------------------------------------------------


def lead_for(company_id: str = "example.com") -> s.NormalizedLead:
    return s.NormalizedLead(
        canonical_company_id=company_id, canonical_domain="example.com", entity_match=enums.EntityMatch.CONFIRMED,
        lead=load("lead_submit_event.json"), provenance="synthetic_fixture",
    )


def check(result=None, lead=None, bundle=None):
    from navan_growth.classification.interface import result_problems

    return result_problems(
        result or load("classification_result_bedrock.json"), lead or lead_for(), bundle or load("evidence_bundle.json"),
        load_rubrics(ROOT / "rubrics"),
    )


def test_pre_route_check_passes_the_fixture_chain():
    assert check() == []
    assert check(result=load("classification_result_jev_blocked.json")) == []


def test_pre_route_check_finds_each_problem():
    assert check(lead=lead_for("other.com"))  # Another company's bundle.
    data = raw("classification_result_bedrock.json")
    assert check(result=s.ClassificationResult.model_validate_json(json.dumps(data | {"evidence_bundle_sha256": "f" * 64})))
    assert check(result=s.ClassificationResult.model_validate_json(json.dumps(data | {"rubric_versions": {"growth": "9.9"}})))
    data["assessments"]["growth"]["evidence_ids"] = ["E9"]
    assert check(result=s.ClassificationResult.model_validate_json(json.dumps(data)))
    bundle = load("evidence_bundle.json")
    bundle.missing_fields.append("x")  # Changed after validation.
    assert check(bundle=bundle)


def test_pre_route_check_rejects_unverified_citation():
    data = raw("evidence_bundle.json")
    data["evidence"][1]["validation_status"] = "excerpt_mismatch"
    data = with_digest(data)
    bundle = s.EvidenceBundle.model_validate_json(json.dumps(data))
    result = s.ClassificationResult.model_validate_json(
        json.dumps(raw("classification_result_bedrock.json") | {"evidence_bundle_sha256": data["bundle_sha256"]})
    )
    assert check(bundle=bundle, result=result) == ["unverified evidence cited: ['E2']"]


def test_model_output_contracts_accept_python_mode_from_strands():
    # Strands calls Model(**tool_input). Strict Python mode would refuse every answer.
    data = raw("classification_result_bedrock.json")["assessments"]
    s.Assessments.model_validate(data)
    data["growth"]["label"] = "explosive"
    with pytest.raises(ValidationError):
        s.Assessments.model_validate(data)
    with pytest.raises(ValidationError):
        s.Assessments.model_validate(raw("classification_result_bedrock.json")["assessments"] | {"tier": 1})
    obs = s.ExtractedObservation(source_id="S1", evidence_type="headcount", observation="o", supporting_excerpt="x",
                                 value={"low": 200, "high": 250, "unit": "employees"}, scope="entity")
    assert obs.value.low == 200


def test_confidence_and_probabilities_refuse_booleans():
    base = {"label": "high"}
    rejects(s.DimensionAssessment[enums.TravelIntensity], base, provider_confidence=True)
    rejects(s.DimensionAssessment[enums.TravelIntensity], base, probabilities={"high": True, "low": False})
    with pytest.raises(ValidationError):
        s.DimensionAssessment[enums.TravelIntensity].model_validate(base | {"provider_confidence": True})


def test_manifest_versions_for_failed_calls_and_not_empty():
    data = raw("run_manifest.json")
    versions = {k: v for k, v in data["versions"].items() if not k.startswith(("model.", "prompt.", "rubric."))}
    rejects(s.RunManifest, data, versions=versions, stage_status=data["stage_status"] | {"classify_bedrock": "failed"})
    rejects(s.RunManifest, data, versions={k: "" for k in data["versions"]})
