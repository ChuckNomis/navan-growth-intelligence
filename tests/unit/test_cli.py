"""The CLI end to end with research off and fake classifiers. No network. Uses the real CSV rows."""

import json

import pytest

from navan_growth import cli
from navan_growth.classification.interface import failed_result, render_input
from navan_growth.domain.enums import ClassificationStatus, Provider
from navan_growth.domain.schemas import Assessments, ClassificationResult

BEDROCK = {"gbv_band": "under_100k", "travel_intensity": "medium", "growth": "stable", "support_complexity": "low",
           "evidence_sufficiency": "insufficient", "misalignment_risk": "unlikely", "contradictions": "none_detected"}
JEV = {"gbv_band": "500k_plus", "travel_intensity": "high", "growth": "rapidly_growing", "support_complexity": "high",
       "evidence_sufficiency": "sufficient", "misalignment_risk": "likely", "contradictions": "none_detected"}
SECRET = "tvly-SYNTHETIC-SECRET-0000"


class Fake:
    def __init__(self, provider, labels=None, seen=None):
        self.provider, self.labels, self.seen = provider, labels, seen

    def classify(self, lead, bundle, rubrics):
        self.seen.append(render_input(lead, bundle))
        if self.labels is None:
            return failed_result(self.provider, "fake", bundle, rubrics, ClassificationStatus.NOT_AUTHORIZED, "no key")
        return ClassificationResult(
            provider=self.provider, model_id="fake", model_version=None, rubric_versions=rubrics.versions(),
            prompt_version="1.0" if self.provider == Provider.BEDROCK else None, evidence_bundle_id=bundle.bundle_id,
            evidence_bundle_sha256=bundle.bundle_sha256, status=ClassificationStatus.OK,
            assessments=Assessments.model_validate({k: {"label": v} for k, v in self.labels.items()}))


def run(tmp_path, monkeypatch, jev_labels, run_id, extra=()):
    seen = []
    monkeypatch.setattr(cli, "load_env", lambda: None)  # Do not read the developer's .env.
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    monkeypatch.setenv("BEDROCK_MODEL_ID", "fake-model")
    monkeypatch.setattr(cli, "classifiers", lambda mode: (Fake(Provider.BEDROCK, BEDROCK, seen),
                                                          Fake(Provider.JEV, jev_labels, seen)))
    code = cli.main(["run", "--scenario", "P-002", "--provider", "shadow", "--research", "off",
                     "--run-id", run_id, "--out", str(tmp_path), *extra])
    assert code == 0
    folder = tmp_path / run_id / "P-002"
    return folder, json.loads((folder / "routing_decision.json").read_text(encoding="utf-8")), seen


def test_run_writes_artifacts_and_shadow_cannot_change_the_decision(tmp_path, monkeypatch):
    folder, with_jev, seen = run(tmp_path, monkeypatch, JEV, "r1")
    _, jev_blocked, _ = run(tmp_path, monkeypatch, None, "r2")
    keep = ("decided_at", "decision_id", "event_id")
    assert {k: v for k, v in with_jev.items() if k not in keep} == {k: v for k, v in jev_blocked.items() if k not in keep}
    assert seen[0] == seen[1]  # Both providers got the same input.
    assert "navan_travel_activity" not in seen[0] and "21 bookings" not in seen[0]  # No post-signup data.
    names = {p.name for p in folder.iterdir()}
    assert {"manifest.json", "input.json", "baseline.json", "evidence.json", "bedrock_assessment.json",
            "jev_assessment.json", "routing_decision.json"} <= names
    manifest = json.loads((tmp_path / "r2" / "P-002" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["stage_status"]["classify_jev"] == "blocked" and manifest["blocked_reasons"]
    for path in tmp_path.rglob("*"):  # docs/security.md T8: no key in any artifact.
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8")


def test_replay_writes_a_revision(tmp_path, monkeypatch):
    folder, _, _ = run(tmp_path, monkeypatch, JEV, "r1")
    assert cli.main(["replay", "--run-id", "r1", "--out", str(tmp_path)]) == 0
    revision = json.loads((folder / "post_signup_revision.json").read_text(encoding="utf-8"))
    assert revision["post_signup_event_id"] == "post-signup-P-002"


def test_frozen_mode_needs_a_run():
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run", "--scenario", "P-002", "--research", "frozen"])
    assert exit_.value.code == 2


def test_a_run_is_never_overwritten(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, JEV, "r1")
    before = (tmp_path / "r1" / "P-002" / "routing_decision.json").read_text(encoding="utf-8")
    assert cli.main(["run", "--scenario", "P-002", "--research", "off", "--run-id", "r1", "--out", str(tmp_path)]) == 2
    assert (tmp_path / "r1" / "P-002" / "routing_decision.json").read_text(encoding="utf-8") == before


def test_frozen_run_keeps_the_original_decision_time(tmp_path, monkeypatch):
    _, first, _ = run(tmp_path, monkeypatch, JEV, "r1")
    folder = tmp_path / "r2" / "P-002"
    code = cli.main(["run", "--scenario", "P-002", "--provider", "shadow", "--research", "frozen", "--from-run", "r1",
                     "--run-id", "r2", "--out", str(tmp_path)])
    assert code == 0
    again = json.loads((folder / "routing_decision.json").read_text(encoding="utf-8"))
    assert again["decided_at"] == first["decided_at"]
    assert (folder / "evidence.json").read_text(encoding="utf-8") == (tmp_path / "r1" / "P-002" / "evidence.json").read_text(encoding="utf-8")


def test_missing_model_configuration_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    assert cli.main(["run", "--scenario", "P-002", "--research", "off", "--run-id", "r9", "--out", str(tmp_path)]) == 2
    assert not (tmp_path / "r9").exists()


def test_report_shows_the_decision_and_escapes_untrusted_text(tmp_path, monkeypatch):
    folder, _, _ = run(tmp_path, monkeypatch, JEV, "r1")
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert "Attio (P-002)" in html and "bedrock (authoritative)" in html and "jev (shadow, recorded only)" in html
    assert "No replay yet" in html
    assert cli.main(["replay", "--run-id", "r1", "--out", str(tmp_path)]) == 0
    assert "Post-signup revision" in (folder / "report.html").read_text(encoding="utf-8")
    assert "No replay yet" not in (folder / "report.html").read_text(encoding="utf-8")
    result = json.loads((folder / "bedrock_assessment.json").read_text(encoding="utf-8"))
    result["assessments"]["growth"]["uncertainty"] = ["<script>alert(1)</script>"]  # Synthetic hostile model text.
    (folder / "bedrock_assessment.json").write_text(json.dumps(result), encoding="utf-8")
    assert cli.main(["report", "--run-id", "r1", "--out", str(tmp_path)]) == 0
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_report_handles_degraded_and_partial_runs(tmp_path, monkeypatch):
    folder, decision, _ = run(tmp_path, monkeypatch, JEV, "r1")
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert f"Tier {decision['baseline_tier']} (baseline) &rarr; Tier {decision['recommended_tier']}" in html
    # A revision without a new decision (P01 or no change) must render.
    assert cli.main(["replay", "--run-id", "r1", "--out", str(tmp_path)]) == 0
    revision = json.loads((folder / "post_signup_revision.json").read_text(encoding="utf-8"))
    (folder / "post_signup_revision.json").write_text(json.dumps(revision | {"new_decision": None}), encoding="utf-8")
    # R01 records no authoritative provider; the role still follows the provider mode.
    (folder / "routing_decision.json").write_text(json.dumps(decision | {"authoritative_provider": None}),
                                                  encoding="utf-8")
    # Synthetic hostile source: only http(s) URLs become links.
    (folder / "sources.json").write_text(json.dumps([{
        "source_id": "S1", "url": "javascript:alert(1)", "source_type": "news", "scope": "entity",
        "published_at": None, "retrieved_at": "2026-12-10T00:00:00Z", "retrieval_status": "ok"}]), encoding="utf-8")
    (tmp_path / "r1" / "P-009").mkdir()  # A scenario that stopped before its manifest.
    assert cli.main(["report", "--run-id", "r1", "--out", str(tmp_path)]) == 1
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert "version 1 stays current" in html and "fell back to the baseline" in html
    assert "bedrock (authoritative)" in html and 'href="javascript' not in html
