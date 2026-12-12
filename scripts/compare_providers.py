"""Write evaluations/results/analysis_v<policy>.json: provider comparison, workload, and two what-if checks.

Run: python scripts/compare_providers.py   (after scripts/final_results.py)
It uses stored evidence and stored labels only. It calls no model and changes no run folder and no policy.
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from final_results import ROOT, RUNS  # It also adds src to the path.

from navan_growth.classification.interface import load_rubrics
from navan_growth.domain.enums import EntityScope, EvidenceType, ValidationStatus
from navan_growth.domain.schemas import ClassificationResult, EvidenceBundle, LeadSubmitEvent, RoutingDecision
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.research.extraction import entity_match
from navan_growth.research.tools import effective_scope
from navan_growth.research.validation import excerpt_count, excerpt_upper_bound
from navan_growth.routing import decision_engine as engine
from navan_growth.routing.baseline import POLICY_VERSION, TIER_2_EMPLOYEES, baseline

# Low to high. "unknown" is outside the order.
ORDER = {"gbv_band": ["under_100k", "100k_to_under_500k", "500k_plus"], "travel_intensity": ["low", "medium", "high"],
         "growth": ["declining", "stable", "growing", "rapidly_growing"], "support_complexity": ["low", "medium", "high"],
         "evidence_sufficiency": ["insufficient", "partial", "sufficient"],
         "misalignment_risk": ["unlikely", "possible", "likely"], "contradictions": ["none_detected", "minor", "material"]}


def wide_below(items, domain, company_name):
    """What-if for Healf: engine._below_150 without its source check. Every verified headcount item about the company can
    set a maximum, not only official pages. An item that also states 150 or more is not a maximum, as in the policy."""
    return [(e, cap) for e in items if e.evidence_type == EvidenceType.HEADCOUNT
            and e.validation_status == ValidationStatus.VERIFIED
            and effective_scope(e, domain, company_name) == EntityScope.ENTITY
            and (cap := excerpt_upper_bound(e.excerpt)) is not None and cap < TIER_2_EMPLOYEES
            and (excerpt_count(e.excerpt) or 0) < TIER_2_EMPLOYEES and (e.value is None or e.value.high < TIER_2_EMPLOYEES)]


def main():
    folders = {d.name: d for run in RUNS for d in sorted((ROOT / "artifacts" / run).glob("P-*"))}
    rubrics = load_rubrics(ROOT / "rubrics")
    labels, unknown = defaultdict(Counter), {"openai": Counter(), "jev": Counter()}
    status = {"openai": Counter(), "jev": Counter()}
    latency, tokens = defaultdict(list), defaultdict(list)
    routing, changed, what_if, mapped = Counter(), [], [], Counter()
    for sid, d in sorted(folders.items()):
        def load(model, name):
            return model.model_validate_json((d / name).read_text(encoding="utf-8"))
        event, bundle = load(LeadSubmitEvent, "input.json"), load(EvidenceBundle, "evidence.json")
        res = {p: load(ClassificationResult, f"{p}_assessment.json") for p in ("openai", "jev")}
        at = load(RoutingDecision, "routing_decision.json").decided_at
        lead = normalize([event])[0]
        lead = lead.model_copy(update={"entity_match": entity_match(lead, bundle)})

        def route(result):
            used = rubrics.model_copy(update={"rubrics": {  # The versions that made these labels (final_results.py).
                k: v.model_copy(update={"version": result.rubric_versions[k]}) for k, v in rubrics.rubrics.items()}})
            return engine.decide(lead, baseline(event), bundle, result, used, at)
        for p, r in res.items():
            status[p][r.status.value] += 1
            if r.usage and r.usage.latency_ms:
                latency[p].append(r.usage.latency_ms)
                tokens[p].append((r.usage.input_tokens or 0) + (r.usage.output_tokens or 0))
        # evidence_sufficiency has no unknown choice, so the adapter maps Jev's "Uncertain" to insufficient (ADR-009).
        uncertain = {w.split(":")[0] for w in res["jev"].warnings if "mapped to" in w}
        mapped.update(sorted(uncertain))
        if all(r.assessments for r in res.values()):
            for dim, order in ORDER.items():
                a, b = (getattr(res[p].assessments, dim).label.value for p in ("openai", "jev"))
                unknown["openai"][dim] += a == "unknown"
                unknown["jev"][dim] += b == "unknown"
                key = ("agree" if a == b else "one_uncertain" if "unknown" in (a, b) or dim in uncertain else
                       "jev_higher" if order.index(b) > order.index(a) else "openai_higher")
                labels[dim][key] += 1
        a, b = route(res["openai"]), route(res["jev"])
        same = {"tier": a.recommended_tier == b.recommended_tier and a.tier_action == b.tier_action,
                "follow_up": a.follow_up_action == b.follow_up_action, "jev_usable": b.status == "ok"}
        routing.update(k for k, v in same.items() if v)
        if not (same["tier"] and same["follow_up"]):
            changed.append({"scenario_id": sid, "company": event.company_name} | {
                p: [int(x.recommended_tier), x.tier_action.value, x.follow_up_action.value, x.rule_ids[0]]
                for p, x in (("openai", a), ("jev", b))})
        original = engine._below_150
        engine._below_150 = wide_below
        try:
            w = route(res["openai"])
        finally:
            engine._below_150 = original
        if (w.recommended_tier, w.tier_action, w.follow_up_action) != (a.recommended_tier, a.tier_action, a.follow_up_action):
            what_if.append({"scenario_id": sid, "company": event.company_name, "run": d.parent.name,
                            "before": [a.tier_action.value, a.rule_ids], "after": [w.tier_action.value, w.rule_ids]})
    final = json.loads((ROOT / "evaluations" / "results" / f"final_v{POLICY_VERSION}.json").read_text(encoding="utf-8"))
    rows = final["decisions"]
    sales = [r for r in rows if r["follow_up"] == "sales_qualification"]
    out = {"policy_version": POLICY_VERSION, "leads": len(folders),
           "labels": {k: dict(v) for k, v in labels.items()},
           "labels_total": dict(sum(labels.values(), Counter())),
           "unknown": {p: dict(c) for p, c in unknown.items()}, "status": {p: dict(c) for p, c in status.items()},
           "jev_uncertain_mapped_by_adapter": dict(mapped),
           "latency_ms": {p: {"n": len(v), "median": statistics.median(v), "max": max(v)} for p, v in latency.items()},
           "tokens": {p: {"median": statistics.median(v)} for p, v in tokens.items()},
           "routing_if_jev_decides": {"same": dict(routing), "changed": changed},
           "sales_qualification_by_baseline_tier": dict(Counter(f"tier_{r['baseline_tier']}" for r in sales)),
           "ae_review": [[r["company"], r["tier_action"], r["recommended_tier"]] for r in rows if r["follow_up"] == "ae_review"],
           "provisional_by_first_rule": dict(Counter(r["rules"][0] for r in rows if r["provisional"])),
           "provisional_by_follow_up": dict(Counter(r["follow_up"] for r in rows if r["provisional"])),
           "what_if_wider_conflict_rule": {"changed": what_if, "note": "Not in the policy. Healf showed the problem, so a result on Healf is not a test."}}
    path = ROOT / "evaluations" / "results" / f"analysis_v{POLICY_VERSION}.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
