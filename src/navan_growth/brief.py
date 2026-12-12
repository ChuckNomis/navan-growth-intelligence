"""The sales summary at the top of report.html: what we found, what to do, and the useful evidence, in plain words.

Code writes it from the stored JSON artifacts. No model writes it, and it changes no decision. A headcount that does
not agree with the form is information only.
"""

from decimal import Decimal

TIER_MEANING = {1: "a large account (Tier 1: $500,000 or more in yearly travel spend)",
                2: "a mid-size account (Tier 2: $100,000 up to $500,000 in yearly travel spend, or 150 or more employees)",
                3: "a small account (Tier 3: below Tier 2)"}

ACTION = {
    "self_service": "No outreach is necessary. Let the customer start on their own.",
    "onboarding_assist": "Offer help to get started, for example an onboarding session.",
    "sales_qualification": "A sales rep should contact the company to check for a larger opportunity.",
    "ae_review": "An account executive should look at this account now.",
    "research_review": "We did not find enough about this company. A person should check it before outreach.",
}

REASON = {
    "MISSING_GBV": "The form gave no yearly travel spend.",
    "MISSING_HEADCOUNT": "The form gave no employee count.",
    "NEAR_THRESHOLD": "The travel spend or the employee count on the form is just below a tier limit.",
    "NEAR_THRESHOLD_ABOVE": "The tier depends on one number that is just above the tier limit.",
    "ENTITY_UNCERTAIN": "We are not sure that the research found the correct company.",
    "STALE_EVIDENCE": "Some of the evidence is old.",
    "CONFLICTING_EVIDENCE": "Some sources do not agree with each other.",
    "QUALIFY_GROWTH": "Signs of growth or of much travel suggest that the company could become a larger account.",
    "GROWTH_UNKNOWN": "We found no current public evidence that shows if the company is growing.",
    "QUALIFIED_GBV_CROSSING": "A verified travel spend puts the company in a different tier.",
    "QUALIFIED_DOWNWARD_CROSSING": "A verified number puts the company in a lower tier. A person must review it.",
    "HEADCOUNT_CROSSING": "A verified employee count puts the company in a different tier.",
    "HEADCOUNT_RANGE_SPANS_THRESHOLD": "The public employee range crosses the 150 limit, so it cannot set the tier.",
    "HIGH_SUPPORT_NEED": "The company will probably need more support (several countries or a regulated business).",
    "EMPLOYEE_CRITERION_ONLY": "The company is in Tier 2 only because of its employee count, not its travel spend.",
    "PROVIDER_UNAVAILABLE": "The automatic analysis failed, so the tier comes only from the numbers on the form.",
    "TIER_DISCREPANCY": "The tier on the form does not agree with the form's own numbers.",
    "LOW_SAMPLE": "There is too little travel activity to judge.",
    "ADOPTION_DECLINE": "Travel bookings went down after signup.",
    "ADOPTION_GROWTH": "Travel bookings went up after signup.",
    "ADOPTION_NEAR_THRESHOLD": "The company was near a tier limit at signup, and its travel activity is healthy.",
    "HEADCOUNT_ESTIMATE_STALE": "More people traveled than the employee count on the form.",
}

TIER_ACTION = {"keep": "Keep the company in Tier {t}.", "upgrade": "Review the proposed Tier {t} upgrade.",
               "downgrade": "Review the proposed Tier {t} downgrade.", "review": "A person must decide the tier."}

REVISION = {
    "none": "There is no travel activity record after signup yet.",
    "confirm": "Travel activity after signup did not change the tier.",
    "upgrade": "Travel spend after signup supports a higher tier.",
    "downgrade": "Travel spend after signup supports a lower tier.",
    "investigate": "Travel activity after signup needs a closer look.",
    "review": "Travel spend after signup points to a different tier. A person must review it.",
}

TOPIC = {"business_model": "What they do", "headcount": "Company size", "funding": "Funding",
         "growth": "Growth", "hiring": "Hiring", "footprint": "Offices and countries", "travel": "Travel",
         "support": "Support needs", "spend": "Spend", "booking_gbv": "Travel spend", "official_filing": "Filings",
         "identity": "Identity", "other": "Other"}

SOURCE = {"direct_primary": "the company's own words", "corroborated_independent": "confirmed by several sources",
          "indirect_proxy": "an indirect sign", "weak_unknown": "a weak source"}


MAX_PER_TOPIC = 3


def _num(value) -> str:
    return f"{Decimal(str(value)):,.0f}"


def _headcount_notes(lead: dict, bundle: dict | None) -> list[str]:
    """Each verified headcount number that does not agree with the form. Information only: it changes nothing."""
    entered = lead.get("estimated_employee_count")
    notes = []
    for e in (bundle or {}).get("evidence", []):
        v = e.get("value")
        if (e["evidence_type"] != "headcount" or e["validation_status"] != "verified" or not v
                or e.get("scope", "entity") != "entity"):  # Another company's count says nothing about this one.
            continue
        low, high = Decimal(v["low"]), Decimal(v["high"])
        found = f"{low:,}" if low == high else f"{low:,} to {high:,}"
        if entered is None:
            notes.append(f"The form gave no employee count. A public source says {found} employees ({e['evidence_id']}).")
        elif not low <= entered <= high:
            notes.append(f"The form says {entered:,} employees, but a public source says {found} "
                         f"({e['evidence_id']}). This note is information only.")
    return notes


def _key_evidence(decision: dict, results: dict, bundle: dict | None) -> list[dict]:
    """Verified items that the main classifier cited or the decision used, and all verified headcount items."""
    main = results.get(decision.get("authoritative_provider") or "", {}).get("assessments") or {}
    cited = {i for a in main.values() for i in a.get("evidence_ids", [])} | set(decision["supporting_evidence_ids"])
    picked = [e for e in (bundle or {}).get("evidence", []) if e["validation_status"] == "verified"
              and e.get("scope", "entity") == "entity"  # Only facts about this company.
              and (e["evidence_id"] in cited or e["evidence_type"] in ("headcount", "booking_gbv"))
              and (e.get("value") or e["evidence_type"] != "headcount")]  # A headcount item with no number says nothing.
    picked.sort(key=lambda e: list(SOURCE).index(e["reliability"]) if e["reliability"] in SOURCE else len(SOURCE))
    kept, count = [], {}
    for e in picked:  # The strongest sources first, at most MAX_PER_TOPIC of each type.
        count[e["evidence_type"]] = count.get(e["evidence_type"], 0) + 1
        if count[e["evidence_type"]] <= MAX_PER_TOPIC:
            kept.append(e)
    return kept


def brief(lead: dict, decision: dict, revision: dict | None, bundle: dict | None, results: dict) -> dict:
    current = (revision or {}).get("new_decision") or decision
    tier = current["recommended_tier"]
    gbv = lead.get("entered_gbv_usd")
    found = [f"{lead['company_name']} entered {'$' + _num(gbv) if gbv is not None else 'no'} yearly travel spend"
             f" and {_num(lead['estimated_employee_count']) + ' employees' if lead.get('estimated_employee_count') is not None else 'no employee count'}"
             f" on the form. That makes it {TIER_MEANING.get(decision['baseline_tier'], 'Tier ' + str(decision['baseline_tier']))}."]
    codes = decision["reason_codes"] + (revision or {}).get("reason_codes", [])
    said = {"MISSING_GBV", "MISSING_HEADCOUNT"}  # The first sentence already says what the form left empty.
    found += [REASON.get(c, f"Reason code {c}.") for c in decision["reason_codes"] if c not in said]
    main = results.get(decision.get("authoritative_provider") or "", {}).get("assessments") or {}
    # R06 matches on growth or on high travel. Name only the sign that the labels have.
    signs = [text for dim, labels, text in (("growth", ("growing", "rapidly_growing"), "growth"),
                                            ("travel_intensity", ("high",), "much travel"))
             if main.get(dim, {}).get("label") in labels]
    if signs:
        found = [f.replace("growth or of much travel", " and of ".join(signs)) for f in found]
    if main.get("travel_intensity", {}).get("label") == "unknown":
        found.append("Travel intensity is unknown: we found no clear evidence of how much the company travels.")
    if revision:
        found.append(REVISION.get(revision["action"], f"Revision: {revision['action']}."))
        found += [REASON.get(c, f"Reason code {c}.") for c in revision.get("reason_codes", [])]
    if current.get("potential_tier"):
        found.append(f"The company can grow into Tier {current['potential_tier']}.")
    if current.get("provisional"):
        found.append("This result is provisional: some important facts are missing.")
    todo = [TIER_ACTION.get(current["tier_action"], "Tier action: {a}. A person must review it.").format(
                t=tier, a=current["tier_action"]),
            f"{str(current['follow_up_priority']).capitalize()} priority. "
            + ACTION.get(current["follow_up_action"], f"Follow-up: {current['follow_up_action']}.")]
    if current.get("needs_human_approval"):
        todo.append("The tier changes only after a person approves it.")
    if "HEADCOUNT_ESTIMATE_STALE" in codes:
        todo.append("Ask the customer for an updated employee count.")
    return {"tier": tier, "found": [f for f in dict.fromkeys(found) if f], "todo": todo,
            "worth_knowing": _headcount_notes(lead, bundle),
            "evidence": [{"topic": TOPIC.get(e["evidence_type"], e["evidence_type"]), "text": e["observation"],
                          "source": SOURCE.get(e["reliability"], e["reliability"]), "url": e.get("source_url"),
                          "id": e["evidence_id"]} for e in _key_evidence(decision, results, bundle)]}


# ADR-021: why each rule matched, from which labels and which sources. Code writes it; no model writes it.
RULE = {
    "R01_DEGRADED": "The automatic analysis failed or did not pass its checks, so the tier comes only from the form.",
    "R02_ENTITY_UNCERTAIN": "The research could not confirm that its sources are about this company.",
    "R03_MATERIAL_CONFLICT": "Sources about the same fact do not agree. When the difference can change the tier, "
                             "a person must decide; when it cannot, the tier stays.",
    "R04_QUALIFIED_GBV_CROSSING": "A verified yearly travel booking value puts the company in a different tier.",
    "R05_HEADCOUNT_CROSSING": "A verified employee count puts the company in a different tier "
                              "(150 or more employees is Tier 2).",
    "R06_QUALIFY_GROWTH": "Signs of growth or of much travel suggest that the company could become a larger account.",
    "R07_HIGH_SUPPORT_NEED": "The company will probably need more support (several countries or a regulated business).",
    "R08_EMPLOYEE_CRITERION_ONLY": "The company is in Tier 2 only because of its employee count, not its travel spend.",
    "R09_MISSING_DATA": "Important facts are missing, so the result is provisional.",
    "R10_BASELINE_SUPPORTED": "Nothing in the evidence changes the tier from the form.",
    "R11_QUALIFIED_DOWNWARD_CROSSING": "A verified number points to a lower tier. The tier never goes down at signup; "
                                       "a person must review it.",
    "R12_HEADCOUNT_RANGE_SPANS": "The public employee range crosses 150, so it cannot set the tier. It is a hint only.",
    "M01_NEAR_THRESHOLD": "A number on the form is just below a tier limit. With high travel or rapid growth, the "
                          "follow-up priority goes up one step.",
    "M02_STALE_EVIDENCE": "Some evidence that the decision or the labels used is old.",
    "M03_TIER_DISCREPANCY": "The tier on the form does not agree with the form's own numbers.",
    "M05_NEAR_ABOVE_THRESHOLD": "The tier depends on one number that is just above the tier limit.",
}
# The labels that a rule reads. R04, R05 and R11 also need the evidence gates (sufficiency and contradictions).
RULE_LABELS = {"R03_MATERIAL_CONFLICT": ("contradictions",),
               "R04_QUALIFIED_GBV_CROSSING": ("evidence_sufficiency", "contradictions"),
               "R05_HEADCOUNT_CROSSING": ("evidence_sufficiency", "contradictions"),
               "R11_QUALIFIED_DOWNWARD_CROSSING": ("evidence_sufficiency", "contradictions"),
               "R06_QUALIFY_GROWTH": ("growth", "travel_intensity"), "R07_HIGH_SUPPORT_NEED": ("support_complexity",),
               "R09_MISSING_DATA": ("evidence_sufficiency",), "R10_BASELINE_SUPPORTED": ("evidence_sufficiency", "growth"),
               "M01_NEAR_THRESHOLD": ("travel_intensity", "growth")}
FORM_ONLY = {"R08_EMPLOYEE_CRITERION_ONLY", "M01_NEAR_THRESHOLD", "M03_TIER_DISCREPANCY", "M05_NEAR_ABOVE_THRESHOLD"}
LABEL = {"growth": "Growth", "travel_intensity": "Travel intensity", "support_complexity": "Support complexity",
         "evidence_sufficiency": "Evidence sufficiency", "contradictions": "Contradictions"}


def _labels(rule: str, main: dict) -> list[dict]:
    shown = []
    for dim in RULE_LABELS.get(rule, ()):
        a = main.get(dim)
        if a is None:
            continue
        # R06 matched on growth (growing) or travel (high); M01 raises the priority on rapid growth or high travel.
        if rule == "R06_QUALIFY_GROWTH" and not (dim == "growth" and a["label"] in ("growing", "rapidly_growing")
                                                or dim == "travel_intensity" and a["label"] == "high"):
            continue
        if rule == "R10_BASELINE_SUPPORTED" and dim == "growth" and a["label"] != "unknown":
            continue  # ADR-023: R10 reads growth only when it is unknown.
        if rule == "M01_NEAR_THRESHOLD" and not (dim == "growth" and a["label"] == "rapidly_growing"
                                                or dim == "travel_intensity" and a["label"] == "high"):
            continue
        shown.append({"name": LABEL.get(dim, dim), "label": a["label"], "evidence_ids": a.get("evidence_ids", []),
                      "note": a.get("uncertainty", [])})
    return shown


def why(decision: dict, results: dict, bundle: dict | None, effects: dict[str, str]) -> list[dict]:
    """Each matched rule in policy order: what it means, if it set the decision, the labels it read (with the model's
    note) and every verified item it used, with its source. `effects` maps an evidence ID to its tier effect
    (evidence_summary.json). An old run has no rule_evidence: a label rule (R06, R07) shows its labels' cited items,
    and other rules show no items ("recorded" false), because the link is not known."""
    main = results.get(decision.get("authoritative_provider") or "", {}).get("assessments") or {}
    items = {e["evidence_id"]: e for e in (bundle or {}).get("evidence", [])}
    per_rule = decision.get("rule_evidence")
    out = []
    for n, rule in enumerate(decision["rule_ids"]):
        meaning = RULE.get(rule, rule)
        if rule == "R10_BASELINE_SUPPORTED" and "GROWTH_UNKNOWN" in decision["reason_codes"]:
            meaning += " Growth is not known."
        labels = _labels(rule, main)
        if per_rule is not None:  # A new run: the decision says what each rule used.
            ids = per_rule.get(rule, [])
        elif rule in ("R06_QUALIFY_GROWTH", "R07_HIGH_SUPPORT_NEED"):  # These rules cite their labels' items.
            ids = [i for lab in labels for i in lab["evidence_ids"]]
        else:
            ids = []
        out.append({
            "rule": rule, "decides": n == 0, "meaning": meaning, "labels": labels,
            "recorded": per_rule is not None or rule in ("R06_QUALIFY_GROWTH", "R07_HIGH_SUPPORT_NEED"),
            "form_only": rule in FORM_ONLY,
            "evidence": [{"id": i, "topic": TOPIC.get(e["evidence_type"], e["evidence_type"]),
                          "found": e["observation"], "excerpt": e["excerpt"],
                          "value": None if not e.get("value") else (
                              f"{e['value']['low']} {e['value']['unit']}" if e["value"]["low"] == e["value"]["high"]
                              else f"{e['value']['low']} to {e['value']['high']} {e['value']['unit']}"),
                          "source": SOURCE.get(e["reliability"], e["reliability"]), "url": e.get("source_url"),
                          "published": e.get("published_at"), "retrieved": e["retrieved_at"][:10],
                          "freshness": e["freshness"], "scope": e["scope"], "effect": effects.get(i), "raw": e}
                         for i in dict.fromkeys(ids) if (e := items.get(i))]})
    return out
