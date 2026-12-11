"""Local CLI (MASTER_PLAN §13). The Lambda handlers will call the same functions (ADR-006).

    python -m navan_growth run --scenario P-002 --provider shadow --research live
    python -m navan_growth run --scenario P-002 --provider bedrock --research frozen --from-run <run_id>
    python -m navan_growth batch --provider shadow --research off [--split development|holdout]
    python -m navan_growth replay --run-id <run_id>
    python -m navan_growth report --run-id <run_id>

Times: the CSV has no timestamps. `submitted_at` is the run time (a present-day simulation). The replay
puts the revision at the end of the simulated 30-day window. Both are recorded in the manifest config.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel

from navan_growth.classification.model import strands_agent
from navan_growth.classification.factory import classifiers
from navan_growth.classification.interface import RubricSet, load_prompt, load_rubrics, scrub
from navan_growth.domain.enums import (
    ClassificationStatus, Provider, ProviderMode, ResearchCompleteness, ResearchMode, StageStatus,
)
from navan_growth.domain.schemas import (
    SCHEMA_VERSION, ClassificationResult, EvidenceBundle, LeadSubmitEvent, NormalizedLead, RoutingDecision,
    RunManifest, Usage, canonical_sha256,
)
from navan_growth.feedback.reassessment import reassess
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.ingestion.parsing import parse_csv
from navan_growth.llm import MODEL_ENV, model_id, model_provider
from navan_growth.report import missing, write_report
from navan_growth.research import agent as research_agent
from navan_growth.research import extraction
from navan_growth.research.tools import ResearchSession
from navan_growth.research.validation import SOURCE_QUALITY_VERSION
from navan_growth.routing.baseline import baseline
from navan_growth.routing.decision_engine import decide, resolve
from navan_growth.routing.explain import evidence_summary

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
SPLIT = ROOT / "evaluations" / "datasets" / "split.yaml"
_STATUS = {ClassificationStatus.OK: StageStatus.OK, ClassificationStatus.NOT_AUTHORIZED: StageStatus.BLOCKED}


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines into the environment. An exported variable wins. Never logs a value."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def write(folder: Path, name: str, data: BaseModel | dict | list) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    text = data.model_dump_json(indent=2) if isinstance(data, BaseModel) else json.dumps(data, indent=2, default=str)
    (folder / name).write_text(text + "\n", encoding="utf-8")


def commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "") if out.returncode == 0 else None
    except OSError:
        return None


def research_live(lead: NormalizedLead, folder: Path, stages: dict, usage: dict, blocked: list) -> tuple[list, ResearchCompleteness]:
    if not os.environ.get("TAVILY_API_KEY"):
        stages["research"], stages["extraction"] = StageStatus.BLOCKED, StageStatus.SKIPPED
        blocked.append("research: TAVILY_API_KEY is not set")
        return [], ResearchCompleteness.FAILED
    provider = model_provider()
    session = ResearchSession(lead.canonical_domain, research_agent.tavily_client())
    outcome = research_agent.run_research(lead, session, research_agent.strands_research_agent(provider, model_id(provider)))
    stages["research"], usage["research"] = outcome.status, outcome.usage
    if session.blocked_reason:
        stages["research"], stages["extraction"] = StageStatus.BLOCKED, StageStatus.SKIPPED
        blocked.append(f"research: {session.blocked_reason}")
    write(folder, "research_trace.json", {"prompt_version": outcome.prompt_version, "status": stages["research"],
                                          "searches": session.searches, "extracts": session.extracts,
                                          "summary": outcome.summary, "warnings": outcome.warnings,
                                          "trace": session.trace})
    write(folder, "sources.json", [s.model_dump(mode="json") for s in session.sources])
    if session.blocked_reason:
        return [], ResearchCompleteness.FAILED
    for sid, text in session.contents.items():  # Raw pages: git ignores artifacts/**/raw/.
        (folder / "raw").mkdir(parents=True, exist_ok=True)
        (folder / "raw" / f"{sid}.txt").write_text(text, encoding="utf-8")
    found = extraction.extract_evidence(lead, session, now(), strands_agent(provider, model_id(provider), max_tokens=extraction.MAX_OUTPUT_TOKENS))
    stages["extraction"], usage["extraction"] = found.status, found.usage
    write(folder, "extraction.json", {"prompt_version": found.prompt_version, "status": found.status,
                                      "warnings": found.warnings, "possible_conflicts": found.possible_conflicts,
                                      "missing_information": found.missing_information})
    ok = outcome.status == StageStatus.OK and found.status == StageStatus.OK
    if not found.evidence and outcome.status == StageStatus.FAILED:
        return [], ResearchCompleteness.FAILED
    return found.evidence, ResearchCompleteness.COMPLETE if ok else ResearchCompleteness.PARTIAL


def run_one(lead_event: LeadSubmitEvent, args, rubrics: RubricSet, run_id: str, out: Path) -> RoutingDecision:
    start = time.monotonic()
    folder = out / run_id / lead_event.scenario_id
    folder.mkdir(parents=True, exist_ok=False)  # FileExistsError: a run is never overwritten.
    decided_at = None
    lead = normalize([lead_event])[0]
    base = baseline(lead_event)
    write(folder, "input.json", lead_event)
    write(folder, "baseline.json", base)
    stages: dict[str, StageStatus] = {}
    usage: dict[str, Usage] = {}
    blocked: list[str] = []
    mode = ResearchMode(args.research)
    if mode == ResearchMode.FROZEN:
        bundle = EvidenceBundle.model_validate_json(
            (out / args.from_run / lead_event.scenario_id / "evidence.json").read_text(encoding="utf-8"))
        if bundle.company_id != lead.canonical_company_id:
            raise SystemExit(f"frozen bundle belongs to {bundle.company_id}")
        # Reproduce the original decision moment, or the evidence would age between runs.
        decided_at = RoutingDecision.model_validate_json((out / args.from_run / lead_event.scenario_id /
                                                          "routing_decision.json").read_text(encoding="utf-8")).decided_at
        stages["research"] = StageStatus.SKIPPED
    else:
        evidence, completeness = ([], ResearchCompleteness.NOT_RUN) if mode == ResearchMode.OFF else \
            research_live(lead, folder, stages, usage, blocked)
        if mode == ResearchMode.OFF:
            stages["research"] = StageStatus.SKIPPED
        bundle = extraction.build_bundle(lead, evidence, completeness, now(),
                                         f"research {mode.value}, run {run_id}", "research_trace.json" if evidence else None)
    write(folder, "evidence.json", bundle)
    lead = lead.model_copy(update={"entity_match": extraction.entity_match(lead, bundle)})
    authoritative, shadow = classifiers(ProviderMode(args.provider))
    results: list[ClassificationResult] = []
    for classifier in (authoritative, shadow):
        if classifier is None:
            continue
        result = classifier.classify(lead, bundle, rubrics)
        results.append(result)
        name = result.provider.value
        write(folder, f"{name}_assessment.json", result)
        stages[f"classify_{name}"] = _STATUS.get(result.status, StageStatus.FAILED)
        usage[f"classify_{name}"] = result.usage
        if result.status == ClassificationStatus.NOT_AUTHORIZED:
            blocked.append(f"classify_{name}: {'; '.join(result.warnings)}")
    decision = decide(lead, base, bundle, results[0], rubrics, decided_at or now())  # Only the authoritative result routes.
    stages["route"] = decision.status
    write(folder, "routing_decision.json", decision)
    write(folder, "evidence_summary.json", evidence_summary(lead, bundle, results, decision))
    versions = {"schema": SCHEMA_VERSION, "routing_policy": decision.policy_version,
                "source_quality": SOURCE_QUALITY_VERSION,
                **{f"rubric.{rid}": v for rid, v in rubrics.versions().items()},
                **{f"model.{r.provider.value}": r.model_id for r in results}}
    if any(r.prompt_version for r in results):
        versions["prompt.classification"] = load_prompt(PROMPTS / "classification.md")[0]
    if mode == ResearchMode.LIVE:  # Frozen evidence keeps the versions in the manifest of its own run.
        versions |= {"prompt.research": load_prompt(PROMPTS / "research.md")[0],
                     "prompt.evidence_extraction": load_prompt(PROMPTS / "evidence_extraction.md")[0],
                     "model.research": f"{model_provider()}:{model_id(model_provider())}",
                     "model.extraction": f"{model_provider()}:{model_id(model_provider())}"}
    write(folder, "manifest.json", RunManifest(
        run_id=run_id, scenario_id=lead_event.scenario_id, created_at=now(), code_commit=commit(),
        provider_mode=ProviderMode(args.provider), research_mode=mode, input_sha256=canonical_sha256(lead_event),
        evidence_bundle_sha256=bundle.bundle_sha256, versions=versions,
        config={"submitted_at": lead_event.submitted_at.isoformat(),
                "time_basis": "frozen: original run" if decided_at else "simulated: run time",
                "region": os.environ.get("AWS_REGION", "us-east-1"), "model_provider": model_provider().value,
                "entity_match": lead.entity_match.value, "from_run": args.from_run},
        stage_status=stages, blocked_reasons=blocked, usage=usage,
        elapsed_ms=int((time.monotonic() - start) * 1000)))
    write_report(folder)
    return decision


def config_problem(args) -> str | None:
    """Check the configuration before any artifact is written, so a run is never half written."""
    try:
        provider = model_provider()
    except ValueError:
        return "set MODEL_PROVIDER to openai or bedrock"
    needed = {Provider(args.provider)} if args.provider in ("openai", "bedrock") else set()
    if args.provider == "shadow" or args.research == "live":
        needed.add(provider)  # Shadow: the MODEL_PROVIDER classifier. Live research: the research and extraction model.
    for p in sorted(needed):
        if not model_id(p):
            return f"set {MODEL_ENV[p]}"
        if p == Provider.OPENAI and not os.environ.get("OPENAI_API_KEY", "").strip():
            return "set OPENAI_API_KEY"
    if args.research == "live" and not all(importlib.util.find_spec(m) for m in ("strands", "tavily")):
        return 'install the research extra: pip install -e ".[research]"'
    if args.research == "frozen" and not (Path(args.out) / args.from_run).is_dir():
        return f"no run {args.from_run} in {args.out}"
    return None


def prepare(args):
    """The rubrics and the parsed rows, or None after a configuration problem (nothing written)."""
    if problem := config_problem(args):
        print(problem, file=sys.stderr)
        return None
    submitted_at = now()
    if args.research == "frozen":  # The same simulated submit time as the original run.
        first = next((Path(args.out) / args.from_run).glob("*/input.json"))
        submitted_at = LeadSubmitEvent.model_validate_json(first.read_text(encoding="utf-8")).submitted_at
    return load_rubrics(ROOT / "rubrics"), *parse_csv(Path(args.dataset), submitted_at)


def summary_line(run_id: str, scenario_id: str, d: RoutingDecision) -> dict:
    return {"run_id": run_id, "scenario_id": scenario_id, "baseline_tier": d.baseline_tier,
            "recommended_tier": d.recommended_tier, "potential_tier": d.potential_tier,
            "tier_action": d.tier_action, "follow_up": [d.follow_up_priority, d.follow_up_action],
            "rules": d.rule_ids, "status": d.status}


def cmd_run(args) -> int:
    if (ready := prepare(args)) is None:
        return 2
    rubrics, rows, errors = ready
    wanted = set(args.scenario)
    selected = [r for r in rows if r.lead.scenario_id in wanted]
    missing = wanted - {r.lead.scenario_id for r in selected}
    if missing or not selected:
        print(f"unknown scenario: {sorted(missing)}; row errors: {errors}", file=sys.stderr)
        return 2
    run_id = args.run_id or now().strftime("%Y%m%dT%H%M%SZ")
    for row in selected:
        try:
            d = run_one(row.lead, args, rubrics, run_id, Path(args.out))
        except FileExistsError:
            print(f"run {run_id} already has {row.lead.scenario_id}: use a new run ID", file=sys.stderr)
            return 2
        print(json.dumps(summary_line(run_id, row.lead.scenario_id, d), default=str))
    return 0


def cmd_batch(args) -> int:
    """All CSV rows (or one split) under one run ID. A failed row is recorded and the batch continues."""
    if (ready := prepare(args)) is None:
        return 2
    rubrics, rows, errors = ready
    if args.split:
        assignments = yaml.safe_load(SPLIT.read_text(encoding="utf-8"))["assignments"]
        rows = [r for r in rows if assignments.get(r.lead.scenario_id) == args.split]
        errors = [e for e in errors if assignments.get(e.scenario_id) in (args.split, None)]  # No ID: keep it.
    run_id = args.run_id or now().strftime("%Y%m%dT%H%M%SZ")
    folder = Path(args.out) / run_id
    if folder.exists():
        print(f"run {run_id} exists: use a new run ID", file=sys.stderr)
        return 2
    summary = {"run_id": run_id, "provider": args.provider, "research": args.research, "from_run": args.from_run,
               "split": args.split, "dataset": args.dataset, "row_errors": errors, "rows": []}
    for row in rows:
        try:
            line = summary_line(run_id, row.lead.scenario_id, run_one(row.lead, args, rubrics, run_id, Path(args.out)))
            manifest = json.loads((folder / row.lead.scenario_id / "manifest.json").read_text(encoding="utf-8"))
            line["degraded_stages"] = [k for k, v in manifest["stage_status"].items() if v in ("degraded", "failed")]
        except (Exception, SystemExit) as error:  # One bad row must not stop the experiment.
            line = {"run_id": run_id, "scenario_id": row.lead.scenario_id, "status": "error",
                    "error": scrub(f"{type(error).__name__}: {error}")[:300]}
        summary["rows"].append(line)
        write(folder, "batch_summary.json", summary)  # After each row: a stopped batch keeps its summary.
        print(json.dumps(line, default=str))
    failed = sum(r["status"] == "error" for r in summary["rows"])
    # For example R01 (baseline fallback), or a stage that ran degraded (P-019: the research agent hit max_tokens).
    degraded = sum(r["status"] not in ("error", "ok") or bool(r.get("degraded_stages")) for r in summary["rows"])
    print(json.dumps({"run_id": run_id, "rows": len(rows), "failed": failed, "degraded": degraded,
                      "row_errors": len(errors)}))
    return 1 if failed or degraded or errors or not rows else 0


def cmd_replay(args) -> int:
    """Load the frozen version 1 first; only then read the post-signup record (temporal isolation)."""
    out = Path(args.out) / args.run_id
    code = 0
    for folder in sorted(p for p in out.iterdir() if p.is_dir()):
        if gaps := missing(folder):  # A failed batch row must not stop the replay of the others.
            print(f"skip {folder.name}: no {', '.join(gaps)}", file=sys.stderr)
            code = 1
            continue
        prior = RoutingDecision.model_validate_json((folder / "routing_decision.json").read_text(encoding="utf-8"))
        lead_event = LeadSubmitEvent.model_validate_json((folder / "input.json").read_text(encoding="utf-8"))
        bundle = EvidenceBundle.model_validate_json((folder / "evidence.json").read_text(encoding="utf-8"))
        auth_file = folder / f"{prior.authoritative_provider.value}_assessment.json" if prior.authoritative_provider else None
        auth = ClassificationResult.model_validate_json(auth_file.read_text(encoding="utf-8")) if auth_file else None
        rows, _ = parse_csv(Path(args.dataset), lead_event.submitted_at)
        post = next(r.post_signup for r in rows if r.lead.scenario_id == lead_event.scenario_id)
        lead = normalize([lead_event])[0]
        # The count the decision used: R01 ignored the bundle, so replay must ignore it too.
        degraded = auth is None or any(r.startswith("R01") for r in prior.rule_ids)
        employees = lead_event.estimated_employee_count if degraded else resolve(lead, bundle, prior.decided_at).employees
        revised_at = post.observed_at if post else lead_event.submitted_at + timedelta(days=30)
        revised_at = max(revised_at, prior.decided_at)
        revision = reassess(prior, post, employees, auth.assessments if auth else None, revised_at,
                            lead_event.submitted_at)
        write(folder, "post_signup_revision.json", revision)
        write_report(folder)
        print(json.dumps({"scenario_id": lead_event.scenario_id, "action": revision.action, "rules": revision.rule_ids,
                          "follow_up_changed": revision.follow_up_changed}, default=str))
    return code


def cmd_report(args) -> int:
    """Write report.html again from the stored JSON. Calls no model and no tool."""
    code = 0
    for folder in sorted(p for p in (Path(args.out) / args.run_id).iterdir() if p.is_dir()):
        if gaps := missing(folder):  # A stopped scenario must not stop the report of the others.
            print(f"skip {folder.name}: no {', '.join(gaps)}", file=sys.stderr)
            code = 1
            continue
        print(write_report(folder))
    return code


def main(argv: list[str] | None = None) -> int:
    load_env()
    parser = argparse.ArgumentParser(prog="navan_growth")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Initial decision for one or more scenarios.")
    run.add_argument("--scenario", action="append", required=True, help="Scenario ID, for example P-002. Repeat for more.")
    batch = sub.add_parser("batch", help="Initial decision for every CSV row, or one split, under one run ID.")
    batch.add_argument("--split", choices=["development", "holdout"], help="Only the rows of this split (split.yaml).")
    for p in (run, batch):
        p.add_argument("--provider", choices=[m.value for m in ProviderMode], default="shadow")
        p.add_argument("--research", choices=[m.value for m in ResearchMode], default="off")
        p.add_argument("--from-run", help="Run ID whose evidence.json the frozen mode reads.")
        p.add_argument("--run-id")
    replay = sub.add_parser("replay", help="Post-signup revision of a stored run.")
    replay.add_argument("--run-id", required=True)
    report = sub.add_parser("report", help="Write report.html for a stored run.")
    report.add_argument("--run-id", required=True)
    for p in (run, batch, replay, report):
        p.add_argument("--dataset", default=str(ROOT / "data" / "prospects.csv"))
        p.add_argument("--out", default=str(ROOT / "artifacts"))
    args = parser.parse_args(argv)
    if args.command in ("run", "batch") and args.research == "frozen" and not args.from_run:
        parser.error("--research frozen needs --from-run")
    return {"run": cmd_run, "batch": cmd_batch, "replay": cmd_replay, "report": cmd_report}[args.command](args)
