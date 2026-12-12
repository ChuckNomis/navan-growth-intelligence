"""Write evaluations/results/final_v<policy>.json: all 43 decisions and the post-signup revisions with one policy version.

Run: python scripts/final_results.py
It uses the stored evidence and classifier results of the runs below. It calls no model and no tool, and it does not
change the run folders. A later run replaces an earlier run for the same scenario.
"""
import json
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))  # Works without `pip install -e`.

from navan_growth.classification.interface import load_rubrics
from navan_growth.domain.enums import ClassificationStatus
from navan_growth.domain.schemas import ClassificationResult, EvidenceBundle, LeadSubmitEvent, RoutingDecision
from navan_growth.feedback.reassessment import reassess
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.ingestion.parsing import parse_csv
from navan_growth.research.extraction import entity_match
from navan_growth.routing.baseline import POLICY_VERSION, baseline
from navan_growth.routing.decision_engine import decide, resolve

# Development batch, two later live runs of development rows (ADR-025, ADR-026), holdout batch.
RUNS = ["20261212T101219Z", "20261212T110854Z", "20261212T112322Z", "20261212T113430Z"]


def write_table(rows: list[dict], path: Path) -> None:
    """The same decisions for a reader: one line for each prospect, with a link to its run folder."""
    def count(n):
        return "unknown" if n is None else f"{n:,}"
    lines = [f"# All {len(rows)} recommendations (rules version {POLICY_VERSION})", "",
             "Written by `python scripts/final_results.py` from the stored evidence. No model call.", "",
             "- The company names are real. The annual GBV and the supplied employee estimates are fictional.",
             "- Each recommendation is a proposal. It is not checked against a verified result.",
             "- \"Provisional\" means that data is missing, old or in conflict.",
             "- The link opens the run folder. Download its `report.html` and open it in a browser.",
             *[f"- {r['scenario_id']} {r['company']}: the rules changed after its run, so its stored report shows the earlier "
               "recommendation." for r in rows if r["changed_from_stored"]], "",
             "| ID | Company | Annual GBV | Employees supplied | Employees used | Tier today | Tier proposed | Tier action | "
             "Next action | Priority | Provisional | Run |", "|" + "---|" * 12]
    lines += [f"| {r['scenario_id']} | {r['company']} | ${r['entered_gbv_usd']:,.0f} | {count(r['estimated_employees'])} | "
              f"{count(r['employees_used'])} | {r['baseline_tier']} | {r['recommended_tier']} | {r['tier_action']} | "
              f"{r['follow_up'].replace('_', ' ')} | {r['priority']} | {'yes' if r['provisional'] else 'no'} | "
              f"[files](../../artifacts/{r['run_id']}/{r['scenario_id']}/) |" for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main():
    folders = {d.name: d for run in RUNS for d in sorted((ROOT / "artifacts" / run).glob("P-*"))}
    rubrics = load_rubrics(ROOT / "rubrics")
    rows, totals = [], Counter()
    for sid, d in sorted(folders.items()):
        def load(model, name):
            return model.model_validate_json((d / name).read_text(encoding="utf-8"))
        event = load(LeadSubmitEvent, "input.json")
        bundle = load(EvidenceBundle, "evidence.json")
        openai, jev = load(ClassificationResult, "openai_assessment.json"), load(ClassificationResult, "jev_assessment.json")
        stored = load(RoutingDecision, "routing_decision.json")
        lead = normalize([event])[0]
        lead = lead.model_copy(update={"entity_match": entity_match(lead, bundle)})
        # The engine refuses labels of another rubric version. Give it the versions that made these labels: the
        # development batch used contradictions v1.4, the later runs v1.5 (ADR-025). "label_rubrics" records them.
        used = rubrics.model_copy(update={"rubrics": {
            k: v.model_copy(update={"version": openai.rubric_versions[k]}) for k, v in rubrics.rubrics.items()}})
        decision = decide(lead, baseline(event), bundle, openai, used, stored.decided_at)
        assert stored.status != "ok" or decision.status == "ok", (sid, decision.rule_ids)  # No silent fallback.
        employees = resolve(lead, bundle, decision.decided_at).employees
        row = {"scenario_id": sid, "company": event.company_name, "run_id": d.parent.name,
               "entered_gbv_usd": event.entered_gbv_usd, "estimated_employees": event.estimated_employee_count,
               "employees_used": employees, "baseline_tier": decision.baseline_tier,
               "recommended_tier": decision.recommended_tier, "potential_tier": decision.potential_tier,
               "tier_action": decision.tier_action, "priority": decision.follow_up_priority,
               "follow_up": decision.follow_up_action, "provisional": decision.provisional, "rules": decision.rule_ids,
               "label_rubrics": openai.rubric_versions, "changed_from_stored": (decision.recommended_tier, decision.tier_action, decision.follow_up_action) !=
                                      (stored.recommended_tier, stored.tier_action, stored.follow_up_action)}
        post = next(r.post_signup for r in parse_csv(ROOT / "data" / "prospects.csv", event.submitted_at)[0]
                    if r.lead.scenario_id == sid)
        if post:
            rev = reassess(decision, post, employees, openai.assessments, max(post.observed_at, decision.decided_at),
                           event.submitted_at)
            row["post_signup"] = {"travelers": post.travelers, "bookings": post.bookings, "growth_pct": post.growth_pct,
                                  "revision": rev.model_dump(mode="json")}
        rows.append(row)
        totals["evidence_items"] += len(bundle.evidence)
        totals["evidence_verified"] += sum(e.validation_status == "verified" for e in bundle.evidence)
        totals["sources"] += len({e.source_id for e in bundle.evidence})
        if ClassificationStatus.OK == openai.status == jev.status:
            for (name, a), (_, b) in zip(openai.assessments, jev.assessments):
                totals["labels"] += 1
                totals["labels_agree"] += a.label == b.label
    out = ROOT / "evaluations" / "results" / f"final_v{POLICY_VERSION}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    counts = {k: dict(Counter(str(r[k]) for r in rows)) for k in
              ("baseline_tier", "recommended_tier", "potential_tier", "tier_action", "follow_up", "provisional")}
    out.write_text(json.dumps({"policy_version": POLICY_VERSION, "runs": RUNS, "rows": len(rows), "counts": counts,
                               "totals": dict(totals), "decisions": rows}, indent=2, default=str) + "\n",
                   encoding="utf-8")
    assert len(rows) == 43, len(rows)
    write_table(rows, out.with_suffix(".md"))
    print(json.dumps({"counts": counts, "totals": dict(totals)}, indent=1))


if __name__ == "__main__":
    main()
