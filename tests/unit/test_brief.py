"""The sales summary. All data here is SYNTHETIC."""

from navan_growth.brief import MAX_PER_TOPIC, brief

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
