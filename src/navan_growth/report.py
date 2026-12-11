"""The human report for one scenario (MASTER_PLAN §13): `artifacts/<run_id>/<scenario_id>/report.html`.

A view of the JSON artifacts only. It computes nothing new; the sales summary at the top (brief.py) puts them in plain words. All text is escaped, because model output and
page excerpts are untrusted. Only http(s) URLs become links.
"""

import json
from html import escape
from pathlib import Path

from navan_growth.brief import brief, why
from navan_growth.domain.schemas import Evidence
from navan_growth.ingestion.entity_resolution import canonical_domain
from navan_growth.research.tools import observed_open

CSS = """body{font:14px/1.45 system-ui,sans-serif;max-width:1100px;margin:2em auto;padding:0 1em;color:#222}
h1{margin-bottom:.2em}h2{border-bottom:1px solid #ccc;padding-bottom:.2em;margin-top:1.8em}
table{border-collapse:collapse;width:100%;margin:.5em 0}th,td{border:1px solid #ddd;padding:4px 6px;
text-align:left;vertical-align:top}th{background:#f4f4f4}.note{background:#fff8e1;border:1px solid #f0d27a;
padding:.6em}.bad{color:#a00;font-weight:600}.ok{color:#070}.muted{color:#777}code{font-size:12px}
.brief{background:#f3f8ff;border:1px solid #b6d0f0;padding:0 1em 1em;margin:1em 0}.brief li{margin:.2em 0}
.rule{background:#fff;border:1px solid #cfdcec;padding:.3em .8em;margin:.6em 0}.rule h4{margin:.4em 0}"""
DECISION_FIELDS = ("baseline_tier", "recommended_tier", "potential_tier", "tier_action", "follow_up_priority",
                   "follow_up_action", "misalignment_risk", "provisional", "needs_human_approval", "status",
                   "rule_ids", "reason_codes", "supporting_evidence_ids", "uncertainties", "review_triggers",
                   "decided_at", "policy_version")


REQUIRED = ("manifest.json", "input.json", "baseline.json", "routing_decision.json")


def missing(folder: Path) -> list[str]:
    """A run that stopped before its manifest has no complete record to report."""
    return [name for name in REQUIRED if not (folder / name).exists()]


def _load(folder: Path, name: str):
    path = folder / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _text(value) -> str:
    if value is None:
        return '<span class="muted">unknown</span>'
    if isinstance(value, list):
        return "<br>".join(_text(v) for v in value) if value else '<span class="muted">none</span>'
    return escape(str(value))


def _link(url: str | None) -> str:
    if not url:
        return _text(None)
    if url.startswith(("https://", "http://")):
        return f'<a href="{escape(url, quote=True)}" rel="noopener noreferrer">{escape(url)}</a>'
    return escape(url)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="muted">None.</p>'
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _pairs(data: dict, keys) -> str:
    return _table(["Field", "Value"], [[escape(k), _text(data.get(k))] for k in keys if k in data])


def render(folder: Path) -> str:
    manifest, lead = _load(folder, "manifest.json"), _load(folder, "input.json")
    base, decision = _load(folder, "baseline.json"), _load(folder, "routing_decision.json")
    bundle, sources = _load(folder, "evidence.json"), _load(folder, "sources.json") or []
    trace, extraction = _load(folder, "research_trace.json"), _load(folder, "extraction.json")
    revision = _load(folder, "post_signup_revision.json")
    results = {p.name.removesuffix("_assessment.json"): json.loads(p.read_text(encoding="utf-8"))
               for p in sorted(folder.glob("*_assessment.json"))}
    authoritative = "jev" if manifest["provider_mode"] == "jev" else next((p for p in results if p != "jev"), "bedrock")
    out = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>{escape(lead['scenario_id'])} "
           f"{escape(lead['company_name'])}</title><style>{CSS}</style></head><body>",
           f"<h1>{escape(lead['company_name'])} ({escape(lead['scenario_id'])})</h1>",
           f"<p>Run <code>{escape(manifest['run_id'])}</code>, provider mode {escape(manifest['provider_mode'])}, "
           f"research {escape(manifest['research_mode'])}, time basis "
           f"{escape(str(manifest['config'].get('time_basis')))}.</p>",
           '<p class="note">The account figures (GBV, employees, supplied tier, post-signup activity) are fictional '
           "exercise data. The company name and domain are real. Research results are from public company-level "
           "sources at run time. This is a proof of concept, not a sales instruction.</p>"]
    if manifest.get("blocked_reasons"):
        out.append('<p class="bad">Blocked: ' + _text(manifest["blocked_reasons"]) + "</p>")

    b = brief(lead, decision, revision, bundle, results)
    out.append('<div class="brief"><h2>Summary for sales</h2>')
    out.append("<h3>What we found</h3><p>" + " ".join(escape(s) for s in b["found"]) + "</p>")
    out.append("<h3>What to do</h3><ul>" + "".join(f"<li><b>{escape(s)}</b></li>" for s in b["todo"]) + "</ul>")
    if b["worth_knowing"]:
        out.append("<h3>Worth knowing</h3><ul>" + "".join(f"<li>{escape(s)}</li>" for s in b["worth_knowing"])
                   + "</ul>")
    summary = _load(folder, "evidence_summary.json")  # None: a run older than the summary (ADR-013).
    out.append(_why(why(decision, results, bundle, {r["evidence_id"]: r["can_change_tier"] for r in summary or []}),
                    lead))
    out.append("<h3>Key evidence</h3>")
    if b["evidence"]:
        topics: dict[str, list] = {}
        for e in b["evidence"]:
            topics.setdefault(e["topic"], []).append(e)
        for topic, items in topics.items():
            out.append(f"<p><b>{escape(topic)}</b></p><ul>" + "".join(
                f"<li>{escape(e['text'])} <span class=muted>({escape(e['source'])}, {_link(e['url'])}, "
                f"{escape(e['id'])})</span></li>" for e in items) + "</ul>")
    else:
        out.append('<p class="muted">No verified evidence was used.</p>')
    out.append('<p class="muted">Code wrote this summary from the decision and the verified evidence below. No model '
               "wrote it. The details for review follow.</p></div>")

    out.append("<h2>1. Decision</h2>")
    out.append(f"<p><b>Tier {escape(str(decision['baseline_tier']))} (baseline) &rarr; Tier "
               f"{escape(str(decision['recommended_tier']))} ({escape(decision['tier_action'])})</b>. Follow-up: "
               f"{escape(str(decision['follow_up_priority']))} {escape(str(decision['follow_up_action']))}. "
               f"The deterministic policy sets the tier; the classifier gives labels only.</p>")
    out.append(_pairs(decision, DECISION_FIELDS))

    out.append("<h2>2. Input and baseline</h2>")
    out.append(_pairs(lead, ("company_name", "company_domain", "entered_gbv_usd", "estimated_employee_count",
                             "estimate_as_of", "supplied_tier", "submitted_at")))
    out.append(_pairs(base, ("computed_tier", "supplied_tier", "tier_discrepancy", "provisional", "reason_codes",
                             "policy_version")))
    out.append(f"<p>Entity match: {_text(manifest['config'].get('entity_match'))}.</p>")

    out.append("<h2>3. Classifier labels</h2>")
    if results:
        names = list(results)
        dims = list(next(iter(results.values())).get("assessments") or {})
        for r in results.values():
            dims += [d for d in (r.get("assessments") or {}) if d not in dims]
        headers = ["Dimension"] + [f"{n} (authoritative)" if n == authoritative else f"{n} (shadow, recorded only)"
                                   for n in names]
        rows = []
        for dim in dims:
            row = [escape(dim)]
            for n in names:
                a = (results[n].get("assessments") or {}).get(dim)
                if a is None:
                    row.append(_text(None))
                    continue
                cell = f"<b>{escape(a['label'])}</b>"
                if a.get("evidence_ids"):
                    cell += " cites " + escape(", ".join(a["evidence_ids"]))
                if a.get("probabilities"):
                    cell += '<br><span class="muted">' + escape(
                        ", ".join(f"{k} {v}" for k, v in a["probabilities"].items())) + "</span>"
                if a.get("uncertainty"):
                    cell += '<br><span class="muted">' + _text(a["uncertainty"]) + "</span>"
                row.append(cell)
            rows.append(row)
        out.append(_table(headers, rows))
        if decision.get("authoritative_provider") is None:
            out.append('<p class="bad">The decision used no classifier result. It fell back to the baseline '
                       "(rule R01).</p>")
        out.append(_table(["Provider", "Model", "Status", "Prompt", "Tokens in/out", "Latency (ms)", "Warnings"], [
            [escape(n), _text(r.get("model_version") or r.get("model_id")), _text(r.get("status")),
             _text(r.get("prompt_version")),
             _text(f"{(r.get('usage') or {}).get('input_tokens')} / {(r.get('usage') or {}).get('output_tokens')}"),
             _text((r.get("usage") or {}).get("latency_ms")), _text(r.get("warnings"))]
            for n, r in results.items()]))
    else:
        out.append('<p class="muted">No classifier result.</p>')

    out.append("<h2>4. Evidence (frozen bundle)</h2>")
    if bundle:
        out.append(_pairs(bundle, ("research_completeness", "missing_fields", "as_of", "provenance",
                                   "bundle_sha256")))
        out.append('<p class="muted">Inference strength: <i>direct</i> is a stated fact; <i>proxy</i> and other '
                   "values are an inference. Only <i>verified</i> items reach the classifiers.</p>")
        out.append(_table(["ID", "Type", "Observation", "Excerpt", "Value", "Scope", "Reliability", "Freshness",
                           "Inference", "Validation", "Source"], [
            [escape(e["evidence_id"]), _text(e["evidence_type"]), _text(e["observation"]),
             f"<q>{escape(e['excerpt'])}</q>", _text(json.dumps(e["value"]) if e.get("value") else None),
             _text(e["scope"]), _text(e["reliability"]), _freshness(e, lead), _text(e["inference_strength"]),
             (f'<span class="ok">{escape(e["validation_status"])}</span>' if e["validation_status"] == "verified"
              else f'<span class="bad">{escape(e["validation_status"])}</span>'), _link(e.get("source_url"))]
            for e in bundle["evidence"]]))
        out.append("<h3>Conflicts</h3>")
        out.append(_table(["Evidence", "Field", "Materiality", "Reason"], [
            [escape(", ".join(c["evidence_ids"])), _text(c["field"]), _text(c["materiality"]), _text(c["reason"])]
            for c in bundle.get("conflicts", [])]))
    if extraction:
        out.append("<h3>Extraction warnings</h3>" + _text(extraction.get("warnings") or []))

    out.append("<h2>5. Research and sources</h2>")
    if trace:
        out.append(f"<p>Status {_text(trace.get('status'))}: {_text(trace.get('searches'))} searches, "
                   f"{_text(trace.get('extracts'))} page extraction attempts. Tool calls (metadata only):</p>")
        if trace.get("warnings"):
            out.append("<p>Warnings: " + _text(trace["warnings"]) + "</p>")
        out.append(_table(["Tool", "Query or URL", "Status", "Reason or error"], [
            [_text(t.get("tool")), _text(t.get("query")) if t.get("query") else _link(t.get("url")),
             _text(t.get("status")), _text(t.get("reason") or t.get("error"))] for t in trace.get("trace", [])]))
    else:
        out.append('<p class="muted">Research did not run in this run.</p>')
    out.append(_table(["ID", "URL", "Type", "Scope", "Published", "Retrieved", "Status"], [
        [escape(s["source_id"]), _link(s["url"]), _text(s["source_type"]), _text(s["scope"]),
         _text(s.get("published_at")), _text(s["retrieved_at"]), _text(s["retrieval_status"])] for s in sources]))

    out.append("<h2>6. Post-signup revision (simulated 30 days later)</h2>")
    if revision:
        new = revision.get("new_decision")
        out.append(f"<p>Action <b>{escape(revision['action'])}</b>, rules {_text(revision['rule_ids'])}, "
                   f"next review {_text(revision.get('next_review_at'))}.</p>")
        if new is None:
            out.append("<p>The decision did not change: version 1 stays current.</p>")
        else:
            out.append(_table(["Field", "Version 1", f"Version {new['version']}"], [
                [escape(k), _text(decision.get(k)), f"<b>{_text(new.get(k))}</b>"
                 if k in revision["changed_fields"] else _text(new.get(k))] for k in DECISION_FIELDS]))
    else:
        out.append('<p class="muted">No replay yet. Run <code>python -m navan_growth replay --run-id '
                   f"{escape(manifest['run_id'])}</code>.</p>")

    out.append("<h2>7. Run record</h2>")
    out.append(_table(["Stage", "Status"], [[escape(k), _text(v)] for k, v in manifest["stage_status"].items()]))
    out.append(_table(["Stage", "Input tokens", "Output tokens", "Latency (ms)"], [
        [escape(k), _text(u.get("input_tokens")), _text(u.get("output_tokens")), _text(u.get("latency_ms"))]
        for k, u in manifest["usage"].items()]))
    out.append(f"<p>End to end: {_text(manifest.get('elapsed_ms'))} ms. Commit {_text(manifest.get('code_commit'))}. "
               "Token counts are measured; no cost is calculated here.</p>")
    out.append(_table(["Version", "Value"], [[escape(k), _text(v)] for k, v in manifest["versions"].items()]))

    out.append("<h2>8. Evidence summary</h2>")
    if summary is not None:
        out.append('<p class="muted">Written by code from the bundle, the classifier results and the decision. No model '
                   "wrote it. \"Can change the tier\" judges each item alone; a conflict, a failed evidence gate or an "
                   "official value can still stop it. \"Used\" means that the decision cites the item.</p>")
        out.append(_table(["ID", "Type", "What it found", "Value", "Source", "Cited by", "Used", "Can change the tier"], [
            [escape(r["evidence_id"]), _text(r["evidence_type"]), _text(r["found"]), _text(r["value"]),
             _link(r["source_url"]), _text(r["cited_by"]), _text(r["used_by_decision"]), _text(r["can_change_tier"])]
            for r in summary]))
    else:
        out.append('<p class="muted">No evidence summary: this run is older than the summary (ADR-013).</p>')
    out.append("</body></html>")
    return "\n".join(out)


def _why(rules: list[dict], lead: dict) -> str:
    """ADR-021: each matched rule, the labels it read and the sources it used, for the sales person."""
    out = ["<h3>Why: each rule and the evidence behind it</h3>",
           '<p class="muted">The first rule sets the tier action. The other rules add follow-up, notes or flags. '
           "Each source is shown with its own words, its date and how far it can be trusted.</p>"]
    for r in rules:
        role = "sets the decision" if r["decides"] else ("a note" if r["rule"].startswith("M") else "also matched")
        out.append(f'<div class="rule"><h4>{escape(r["rule"])} <span class="muted">({role})</span></h4>'
                   f"<p>{escape(r['meaning'])}</p>")
        for lab in r["labels"]:
            cited = f" from {escape(', '.join(lab['evidence_ids']))}" if lab["evidence_ids"] else ""
            note = f"<br><span class=muted>Model note: {_text(lab['note'])}</span>" if lab["note"] else ""
            out.append(f"<p>Label <b>{escape(lab['name'])}: {escape(lab['label'])}</b>{cited}.{note}</p>")
        if r["evidence"]:
            out.append(_table(["ID", "What the source says", "Value", "Source", "Date", "Freshness", "Can change the tier"], [
                [escape(e["id"]), f"<b>{escape(e['topic'])}</b>: {escape(e['found'])}<br><q>{escape(e['excerpt'])}</q>",
                 _text(e["value"]), f"{escape(e['source'])}<br>{_link(e['url'])}",
                 f"published {_text(e['published'])}<br>retrieved {escape(e['retrieved'])}",
                 _freshness(e["raw"], lead), _text(e["effect"])] for e in r["evidence"]]))
        elif not r["recorded"]:
            out.append('<p class="muted">This run is older than the rule explanation (ADR-021): the items that this rule '
                       "used are not recorded. The decision's items are in Key evidence and the evidence summary.</p>")
        elif r["form_only"]:
            out.append('<p class="muted">This rule reads the numbers on the form.</p>')
        else:
            out.append('<p class="muted">No evidence item is recorded for this rule.</p>')
        out.append("</div>")
    return "\n".join(out)


def _freshness(e: dict, lead: dict) -> str:
    """ADR-019: a live job page shows the date the code observed it open. That is not a publication date."""
    seen = observed_open(Evidence.model_validate_json(json.dumps(e)), canonical_domain(lead["company_domain"]),
                         lead["company_name"])
    return _text(e["freshness"]) + (f"; observed open on {seen.isoformat()}" if seen else "")


def write_report(folder: Path) -> Path:
    path = folder / "report.html"
    path.write_text(render(folder), encoding="utf-8")
    return path
