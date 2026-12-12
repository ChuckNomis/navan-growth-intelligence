"""The sales summary. All data here is SYNTHETIC."""

from navan_growth.brief import MAX_PER_TOPIC, brief, why

LEAD = {"company_name": "Acme", "entered_gbv_usd": "48000", "estimated_employee_count": 155}
DECISION = {"baseline_tier": 2, "recommended_tier": 2, "potential_tier": None, "tier_action": "keep",
            "follow_up_priority": "low", "follow_up_action": "onboarding_assist", "provisional": False,
            "needs_human_approval": False, "reason_codes": ["EMPLOYEE_CRITERION_ONLY"],
            "supporting_evidence_ids": [], "authoritative_provider": "openai"}


def ev(i, kind, low=None, high=None, status="verified", reliability="direct_primary"):
    value = {"low": str(low), "high": str(high or low), "unit": "employees"} if low is not None else None
    return {"evidence_id": i, "evidence_type": kind, "observation": f"obs {i}", "value": value,
            "validation_status": status, "reliability": reliability, "source_url": "https://acme.example"}


def test_plain_text_and_headcount_disagreement_is_information_only():
    bundle = {"evidence": [ev("E1", "headcount", 79), ev("E2", "headcount", 150, 200), ev("E3", "headcount"),
                           ev("E4", "headcount", 10, status="rejected")]}
    b = brief(LEAD, DECISION, None, bundle, {})
    assert "$48,000" in b["found"][0] and "Tier 2" in b["found"][0]
    assert b["todo"][0] == "Keep the company in Tier 2." and "onboarding" in b["todo"][1]
    assert b["worth_knowing"] == ["The form says 155 employees, but a public source says 79 (E1). "
                                  "This note is information only."]  # E2 contains 155; E4 is rejected.
    assert [e["id"] for e in b["evidence"]] == ["E1", "E2"]  # A headcount item with no number is dropped.


def test_key_evidence_is_cited_verified_strongest_first_and_capped():
    items = [ev(f"E{i}", "footprint", reliability="weak_unknown" if i == 0 else "direct_primary") for i in range(5)]
    items.append(ev("E9", "growth"))  # Not cited.
    results = {"openai": {"assessments": {"support_complexity": {"evidence_ids": [f"E{i}" for i in range(5)]}}}}
    b = brief(LEAD | {"estimated_employee_count": None}, DECISION | {"reason_codes": ["MISSING_HEADCOUNT"]}, None,
              {"evidence": items}, results)
    assert [e["id"] for e in b["evidence"]] == ["E1", "E2", "E3"][:MAX_PER_TOPIC]
    assert "no employee count" in b["found"][0] and len(b["found"]) == 1  # Said once, not twice.


def test_revision_drives_what_to_do():
    revision = {"action": "confirm", "reason_codes": ["ADOPTION_GROWTH"],
                "new_decision": DECISION | {"follow_up_priority": "medium", "follow_up_action": "sales_qualification",
                                            "potential_tier": 1}}
    b = brief(LEAD, DECISION, revision, None, {})
    assert "sales rep" in b["todo"][1] and "Travel bookings went up after signup." in b["found"]
    assert "The company can grow into Tier 1." in b["found"] and b["evidence"] == []


def test_unknown_values_do_not_break_the_report_and_cleared_potential_stays_cleared():
    revision = {"action": "confirm", "reason_codes": ["FUTURE_CODE", "HEADCOUNT_ESTIMATE_STALE"],
                "new_decision": DECISION | {"tier_action": "future_action", "follow_up_action": "future_follow_up"}}
    b = brief(LEAD, DECISION | {"potential_tier": 1}, revision, None, {})
    assert "Reason code FUTURE_CODE." in b["found"] and not any("grow into" in f for f in b["found"])
    assert "future_action" in b["todo"][0] and "future_follow_up" in b["todo"][1]
    assert "Ask the customer for an updated employee count." in b["todo"]


def test_decimal_headcount_is_not_truncated():
    b = brief(LEAD, DECISION, None, {"evidence": [ev("E1", "headcount", "155.9")]}, {})
    assert "155.9" in b["worth_knowing"][0]


def test_facts_about_another_company_are_not_shown():
    other = ev("E1", "headcount", 0) | {"scope": "unknown"}
    b = brief(LEAD, DECISION, None, {"evidence": [other, ev("E2", "funding") | {"scope": "unknown"}]},
              {"openai": {"assessments": {"x": {"evidence_ids": ["E2"]}}}})
    assert b["worth_knowing"] == [] and b["evidence"] == []


def full(i, kind, excerpt):
    return ev(i, kind) | {"excerpt": excerpt, "freshness": "current", "scope": "entity", "published_at": "2026-11-01",
                          "retrieved_at": "2026-12-11T10:00:00Z"}


def test_why_shows_each_rule_with_its_labels_and_sources():
    """ADR-021. A new run: rule_evidence says which items each rule used."""
    bundle = {"evidence": [full("E1", "hiring", "Engineer, London"), full("E2", "headcount", "Employees Now: 172"),
                           full("E3", "headcount", "fewer than 100 employees")]}
    results = {"openai": {"assessments": {
        "growth": {"label": "growing", "evidence_ids": ["E1"], "uncertainty": ["Three current roles."]},
        "travel_intensity": {"label": "low", "evidence_ids": [], "uncertainty": []},
        "contradictions": {"label": "minor", "evidence_ids": ["E2", "E3"], "uncertainty": []}}}}
    decision = DECISION | {"rule_ids": ["R03_MATERIAL_CONFLICT", "R06_QUALIFY_GROWTH", "M02_STALE_EVIDENCE"],
                           "rule_evidence": {"R03_MATERIAL_CONFLICT": ["E2", "E3"], "R06_QUALIFY_GROWTH": ["E1"]}}
    rules = why(decision, results, bundle, {"E2": "yes: count 172 >= 150"})
    assert [(r["rule"], r["decides"]) for r in rules] == [
        ("R03_MATERIAL_CONFLICT", True), ("R06_QUALIFY_GROWTH", False), ("M02_STALE_EVIDENCE", False)]
    assert [e["id"] for e in rules[0]["evidence"]] == ["E2", "E3"] and rules[0]["evidence"][0]["effect"].startswith("yes")
    assert rules[0]["labels"][0]["label"] == "minor"  # The model's label is shown, also when the code decided.
    assert [lab["name"] for lab in rules[1]["labels"]] == ["Growth"]  # Travel low did not match R06.
    assert rules[1]["labels"][0]["note"] == ["Three current roles."] and rules[1]["evidence"][0]["excerpt"] == "Engineer, London"
    assert rules[2]["evidence"] == []


def test_why_for_an_old_run_uses_the_label_citations_and_the_supporting_items():
    bundle = {"evidence": [full("E1", "hiring", "Engineer, London"), full("E2", "headcount", "Employees Now: 172")]}
    results = {"openai": {"assessments": {"growth": {"label": "growing", "evidence_ids": ["E1"], "uncertainty": []}}}}
    decision = DECISION | {"rule_ids": ["R05_HEADCOUNT_CROSSING", "R06_QUALIFY_GROWTH"],
                           "supporting_evidence_ids": ["E2", "E1"]}  # No rule_evidence key.
    rules = why(decision, results, bundle, {})
    assert rules[0]["evidence"] == [] and not rules[0]["recorded"]  # The link is not known: no invented sources.
    assert [e["id"] for e in rules[1]["evidence"]] == ["E1"] and rules[1]["recorded"]  # R06 cites its label's items.


def test_why_shows_the_labels_that_raise_the_priority_near_a_limit():
    results = {"openai": {"assessments": {"travel_intensity": {"label": "high", "evidence_ids": ["E1"], "uncertainty": []},
                                          "growth": {"label": "stable", "evidence_ids": [], "uncertainty": []}}}}
    rules = why(DECISION | {"rule_ids": ["R10_BASELINE_SUPPORTED", "M01_NEAR_THRESHOLD"], "rule_evidence": {}},
                results, {"evidence": []}, {})
    assert [lab["name"] for lab in rules[1]["labels"]] == ["Travel intensity"] and rules[1]["form_only"]


def test_why_says_that_growth_is_not_known():
    """ADR-023."""
    r10 = DECISION | {"rule_ids": ["R10_BASELINE_SUPPORTED"], "rule_evidence": {}}
    text = lambda codes: why(r10 | {"reason_codes": codes}, {}, {"evidence": []}, {})[0]["meaning"]  # noqa: E731
    assert text(["GROWTH_UNKNOWN"]).endswith("Growth is not known.") and "Growth" not in text([])
    for label, shown in (("unknown", True), ("stable", False)):  # The model's note is the reason (Codex review).
        results = {"openai": {"assessments": {"growth": {"label": label, "evidence_ids": [], "uncertainty": ["No dates."]}}}}
        labels = why(r10, results, {"evidence": []}, {})[0]["labels"]
        assert [(x["name"], x["note"]) for x in labels] == ([("Growth", ["No dates."])] if shown else [])


def test_an_upgrade_is_a_proposal_to_review_and_unknown_travel_is_said():
    """P-002: the report asked Sales to move the company up, and its growth sentence also named travel."""
    decision = DECISION | {"baseline_tier": 3, "tier_action": "upgrade", "follow_up_action": "ae_review",
                           "follow_up_priority": "high", "needs_human_approval": True,
                           "reason_codes": ["HEADCOUNT_CROSSING", "QUALIFY_GROWTH"]}

    def found(growth, travel):
        labels = {"growth": {"label": growth}, "travel_intensity": {"label": travel}}
        return brief(LEAD, decision, None, None, {"openai": {"assessments": labels}})["found"]
    b = brief(LEAD, decision, None, None, {})
    assert b["todo"] == ["Review the proposed Tier 2 upgrade.",
                         "High priority. An account executive should look at this account now.",
                         "The tier changes only after a person approves it."]
    assert "Signs of growth suggest that the company could become a larger account." in found("growing", "unknown")
    assert "Travel intensity is unknown: we found no clear evidence of how much the company travels." in found("growing", "unknown")
    assert "Signs of much travel suggest that the company could become a larger account." in found("stable", "high")
    assert not any("unknown" in f for f in found("growing", "low"))
    assert "Signs of growth or of much travel suggest that the company could become a larger account." in b["found"]  # No labels.
