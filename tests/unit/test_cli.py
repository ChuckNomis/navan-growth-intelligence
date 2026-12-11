"""The CLI end to end with research off and fake classifiers. No network. Uses the real CSV rows."""

import argparse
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
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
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
            "jev_assessment.json", "routing_decision.json", "evidence_summary.json"} <= names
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
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    assert cli.main(["run", "--scenario", "P-002", "--research", "off", "--run-id", "r9", "--out", str(tmp_path)]) == 2
    assert not (tmp_path / "r9").exists()


@pytest.mark.parametrize("env, problem", [
    ({"MODEL_PROVIDER": "openai", "OPENAI_MODEL_ID": "m"}, "set OPENAI_API_KEY"),
    ({"MODEL_PROVIDER": "openai", "OPENAI_API_KEY": "sk-SYNTHETIC"}, "set OPENAI_MODEL_ID"),
    ({"MODEL_PROVIDER": "azure"}, "set MODEL_PROVIDER to openai or bedrock"),
    ({"MODEL_PROVIDER": "jev"}, "set MODEL_PROVIDER to openai or bedrock"),  # Jev is a shadow, not a model provider.
    ({"MODEL_PROVIDER": "openai", "OPENAI_MODEL_ID": "  ", "OPENAI_API_KEY": "sk-SYNTHETIC"}, "set OPENAI_MODEL_ID"),
    ({"MODEL_PROVIDER": "openai", "OPENAI_MODEL_ID": "m", "OPENAI_API_KEY": " "}, "set OPENAI_API_KEY"),
])
def test_openai_configuration_is_checked_before_a_run(env, problem, monkeypatch):
    """ADR-016. SYNTHETIC values; no model call."""
    for name in ("MODEL_PROVIDER", "OPENAI_MODEL_ID", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    args = argparse.Namespace(provider="shadow", research="off", from_run=None, out="artifacts")
    assert cli.config_problem(args) == problem


def test_report_shows_the_decision_and_escapes_untrusted_text(tmp_path, monkeypatch):
    folder, _, _ = run(tmp_path, monkeypatch, JEV, "r1")
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert "Attio (P-002)" in html and "bedrock (authoritative)" in html and "jev (shadow, recorded only)" in html
    assert "No replay yet" in html and "8. Evidence summary" in html and "older than the summary" not in html
    assert "Summary for sales" in html and "What to do" in html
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


def batch(tmp_path, monkeypatch, *extra, fail=None):
    """Research off and fake classifiers. `fail`: the scenario whose classification raises (a SYNTHETIC fault)."""
    class Faulty(Fake):
        def classify(self, lead, bundle, rubrics):
            if lead.lead.scenario_id == fail:
                raise RuntimeError(f"synthetic fault {SECRET}")
            return super().classify(lead, bundle, rubrics)

    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    monkeypatch.setattr(cli, "classifiers", lambda mode: (Faulty(Provider.BEDROCK, BEDROCK, []),
                                                          Faulty(Provider.JEV, JEV, [])))
    monkeypatch.setenv("BEDROCK_MODEL_ID", "fake-model")
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
    return cli.main(["batch", "--research", "off", "--run-id", "b1", "--out", str(tmp_path), *extra])


def test_batch_continues_after_a_failed_row_and_writes_a_summary(tmp_path, monkeypatch, capsys):
    assert batch(tmp_path, monkeypatch, fail="P-003") == 1
    summary = json.loads((tmp_path / "b1" / "batch_summary.json").read_text(encoding="utf-8"))
    rows = {r["scenario_id"]: r for r in summary["rows"]}
    assert len(rows) == 43 and summary["provider"] == "shadow" and not summary["row_errors"]
    assert rows["P-003"]["status"] == "error" and SECRET not in rows["P-003"]["error"]
    assert all(r["status"] == "ok" for sid, r in rows.items() if sid != "P-003")
    assert (tmp_path / "b1" / "P-004" / "report.html").exists()  # The row after the failure ran.
    assert len(capsys.readouterr().out.strip().splitlines()) == 44  # One line for each row and a total.
    assert cli.main(["replay", "--run-id", "b1", "--out", str(tmp_path)]) == 1  # P-003 is skipped, not fatal.
    assert (tmp_path / "b1" / "P-004" / "post_signup_revision.json").exists()


def test_batch_error_text_has_no_key_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    long = "x" * 290 + SECRET  # The cut at 300 characters must not keep a key prefix.
    assert SECRET[:10] not in cli.scrub(long)[:300]


def test_batch_exit_code_counts_degraded_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setenv("BEDROCK_MODEL_ID", "fake-model")
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
    monkeypatch.setattr(cli, "classifiers", lambda mode: (Fake(Provider.BEDROCK, None, []), None))  # Not authorized.
    assert cli.main(["batch", "--research", "off", "--split", "holdout", "--run-id", "b2", "--out", str(tmp_path)]) == 1
    rows = json.loads((tmp_path / "b2" / "batch_summary.json").read_text(encoding="utf-8"))["rows"]
    assert {r["status"] for r in rows} == {"degraded"}


def test_batch_split_ignores_row_errors_of_the_other_split(tmp_path, monkeypatch):
    """SYNTHETIC fault: P-002 (holdout) gets a GBV that does not parse."""
    text = (cli.ROOT / "data" / "prospects.csv").read_text(encoding="utf-8")
    bad = tmp_path / "bad.csv"
    bad.write_text("\n".join(l.replace('"$', '"$x', 1) if l.startswith("P-002,") else l
                             for l in text.splitlines()), encoding="utf-8")
    assert "$x" in bad.read_text(encoding="utf-8")
    assert batch(tmp_path, monkeypatch, "--split", "development", "--dataset", str(bad)) == 0
    assert batch(tmp_path / "h", monkeypatch, "--split", "holdout", "--dataset", str(bad)) == 1


def test_batch_split_and_no_overwrite(tmp_path, monkeypatch):
    assert batch(tmp_path, monkeypatch, "--split", "holdout") == 0
    rows = json.loads((tmp_path / "b1" / "batch_summary.json").read_text(encoding="utf-8"))["rows"]
    assert len(rows) == 15 and "P-002" in {r["scenario_id"] for r in rows}
    assert batch(tmp_path, monkeypatch) == 2  # The run ID exists.


def test_batch_counts_a_row_with_a_degraded_stage(tmp_path, monkeypatch, capsys):
    """SYNTHETIC: P-019's research stage ran degraded, but its decision status is ok (ADR-018)."""
    original = cli.run_one

    def run_one(lead, args, rubrics, run_id, out):
        decision = original(lead, args, rubrics, run_id, out)
        if lead.scenario_id == "P-019":
            path = out / run_id / "P-019" / "manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["stage_status"]["research"] = "degraded"
            path.write_text(json.dumps(manifest), encoding="utf-8")
        return decision

    monkeypatch.setattr(cli, "run_one", run_one)
    assert batch(tmp_path, monkeypatch) == 1
    rows = {r["scenario_id"]: r for r in json.loads((tmp_path / "b1" / "batch_summary.json").read_text(encoding="utf-8"))["rows"]}
    assert rows["P-019"]["status"] == "ok" and rows["P-019"]["degraded_stages"] == ["research"]
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["degraded"] == 1
