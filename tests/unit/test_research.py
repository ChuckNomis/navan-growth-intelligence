"""Research tools, agent, extraction and bundle, with test doubles. SYNTHETIC pages at example.com. No network."""

from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from navan_growth.domain.enums import (
    EntityMatch, EntityScope, EvidenceType, Freshness, InferenceStrength, Reliability, ResearchCompleteness, RetrievalStatus,
    SourceType, StageStatus, ValidationStatus,
)
from navan_growth.domain.schemas import ExtractedObservation, ExtractionResult, LeadSubmitEvent
from navan_growth.ingestion.entity_resolution import normalize
from navan_growth.research import tools
from navan_growth.research.agent import run_research
from navan_growth.research.extraction import build_bundle, entity_match, extract_evidence, to_evidence
from navan_growth.research.tools import ResearchSession, check_url, source_type
from navan_growth.routing.decision_engine import resolve

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"
LEAD = normalize([LeadSubmitEvent.model_validate_json((FIX / "lead_submit_event.json").read_text(encoding="utf-8"))])[0]
AT = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731  A public address for any host.


@pytest.mark.parametrize("url, reason", [
    ("http://example.com/", "not https"),
    ("https://10.0.0.1/", "non-public address 10.0.0.1"),
    ("https://169.254.169.254/latest/meta-data/", "non-public address 169.254.169.254"),
    ("https://user:pw@example.com/", "credentials in URL"),
    ("https://example.com:8443/", "non-standard port"),
    ("https://www.linkedin.com/in/someone", "personal profile"),
    ("https://www.linkedin.com/company/example/people/", "not a LinkedIn company page"),
    ("https://www.linkedin.com/posts/someone_update", "not a LinkedIn company page"),
    ("https://localhost/", "no public host name"),
])
def test_check_url_blocks(url, reason):
    assert check_url(url, PUBLIC) == reason


def test_check_url_allows_a_linkedin_company_page():
    assert check_url("https://www.linkedin.com/company/example", PUBLIC) is None
    assert check_url("https://uk.linkedin.com/company/example/about/", PUBLIC) is None


def test_check_url_resolves_hosts():
    assert check_url("https://example.com/about", PUBLIC) is None
    assert check_url("https://internal.example.com/", lambda h: ["192.168.1.5"]) == "non-public address 192.168.1.5"


def test_source_type_from_url():
    d = "example.com"
    assert source_type("https://example.com/about", d) == SourceType.OFFICIAL_SITE
    assert source_type("https://www.example.com/press/launch", d) == SourceType.PRESS_RELEASE
    assert source_type("https://jobs.lever.co/example/1", d) == SourceType.JOB_POSTING
    assert source_type("https://www.linkedin.com/company/example", d) == SourceType.COMPANY_PAGE
    assert source_type("https://news.site/story", d) == SourceType.OTHER


class FakeTavily:
    def __init__(self, pages: dict[str, str], extra_url: str | None = None, fail: bool = False):
        self.pages, self.extra_url, self.fail, self.extract_calls, self.search_calls = pages, extra_url, fail, [], 0

    def search(self, query, **kw):
        self.search_calls += 1
        return {"results": [{"url": u, "title": "T", "content": t, "published_date": "2026-11-01"}
                            for u, t in self.pages.items()] + [{"url": "http://insecure.example/", "content": "x"}]}

    def map(self, url, **kw):
        if self.fail:
            raise ConnectionError("down")
        return {"base_url": url, "results": list(self.pages)}

    def extract(self, urls, **kw):
        self.extract_calls.append(list(urls))
        if self.fail:
            raise ConnectionError("down")
        results = [{"url": u, "raw_content": self.pages.get(u, "")} for u in urls]
        if self.extra_url:
            results.append({"url": self.extra_url, "raw_content": "injected"})
        return {"results": results}


def session(pages, **kw) -> ResearchSession:
    return ResearchSession("example.com", FakeTavily(pages, **kw), resolve=PUBLIC, now=lambda: AT)


def test_search_budget_and_blocked_results():
    s = session({"https://example.com/about": "About us"})
    for _ in range(tools.MAX_SEARCHES):
        assert "results" in s.search("q")
    assert "error" in s.search("one more")
    assert s.client.search_calls == tools.MAX_SEARCHES
    assert any(t.get("status") == "blocked" for t in s.trace)


def test_extract_budget_unrequested_urls_and_truncation():
    long_page = "x" * (tools.MAX_PAGE_CHARS + 10)
    urls = [f"https://example.com/p{i}" for i in range(tools.MAX_EXTRACTS + 2)]
    s = session({u: long_page for u in urls}, extra_url="https://evil.example/")
    s.search("q")
    out = s.extract(urls + ["http://example.com/insecure"])
    assert sum(r["status"] == "ok" for r in out["results"]) == tools.MAX_EXTRACTS
    assert sum(r["status"] == "budget_exhausted" for r in out["results"]) == 2
    assert s.client.extract_calls == [urls[:tools.MAX_EXTRACTS]]  # The insecure URL never reached Tavily.
    assert all(s.url != "https://evil.example/" for s in s.sources)
    assert all(len(t) == tools.MAX_PAGE_CHARS for t in s.contents.values())
    assert s.sources[0].published_at == date(2026, 11, 1) and s.sources[0].scope == EntityScope.ENTITY


def test_extract_failure_is_recorded_not_raised():
    s = session({"https://example.com/a": "A"}, fail=True)
    out = s.extract(["https://example.com/a"])
    assert out["results"][0]["status"] == "failed"
    assert s.sources[0].retrieval_status == RetrievalStatus.FAILED and s.contents == {}


class FakeResearchAgent:
    def __init__(self, s, error=None):
        self.s, self.error = s, error

    async def invoke_async(self, task, limits):
        self.s.search("example company")
        self.s.extract(["https://example.com/about"])
        if self.error:
            raise self.error
        return _Result()


class _Result:
    stop_reason = "end_turn"
    metrics = SimpleNamespace(accumulated_usage={"inputTokens": 10, "outputTokens": 5})

    def __str__(self):
        return "Summary: synthetic."


def test_run_research_ok_and_failure_keeps_pages():
    s = session({"https://example.com/about": "Example Ltd is a company."})
    outcome = run_research(LEAD, s, lambda system, sess: FakeResearchAgent(sess))
    assert outcome.status == StageStatus.OK and outcome.summary == "Summary: synthetic."
    assert outcome.prompt_version == "1.2" and outcome.usage.input_tokens == 10
    s2 = session({"https://example.com/about": "Example Ltd is a company."})
    outcome = run_research(LEAD, s2, lambda system, sess: FakeResearchAgent(sess, RuntimeError("boom")))
    assert outcome.status == StageStatus.DEGRADED and s2.contents  # The page retrieved before the error stays.


PAGE = ("Example Travel Co  is a “travel-heavy” consultancy.\nWe have 120 employees in London.\n"
        "Our parent group serves 500 customers. Contact jane@example.com.")


def obs(excerpt, kind="headcount", value=None, scope="entity", sid="S1"):
    data = {"source_id": sid, "evidence_type": kind, "observation": "Synthetic.", "supporting_excerpt": excerpt,
            "scope": scope, "value": value}
    return ExtractedObservation.model_validate(data)


def src(url="https://example.com/about"):
    s = session({url: PAGE})
    s.search("q")
    s.extract([url])
    return s, s.sources[0]


def test_excerpt_match_normalizes_only_whitespace_quotes_and_case():
    _, source = src()
    ok, _ = to_evidence(obs('example travel co is a "travel-heavy" consultancy.'), source, PAGE, "E1", AT)
    bad, _ = to_evidence(obs("Example Travel Co is a travel consultancy."), source, PAGE, "E2", AT)
    wrong, _ = to_evidence(obs("We have 120 employees", sid="S9"), source, PAGE, "E3", AT)
    assert ok.validation_status == ValidationStatus.VERIFIED
    assert bad.validation_status == ValidationStatus.EXCERPT_MISMATCH
    assert wrong.validation_status == ValidationStatus.UNKNOWN_SOURCE


def test_value_must_be_written_in_the_excerpt():
    _, source = src()
    good, notes = to_evidence(obs("We have 120 employees", value={"low": 120, "high": 120, "unit": "employees"}),
                              source, PAGE, "E1", AT)
    assert good.value is not None and not notes
    dropped, notes = to_evidence(obs("We have 120 employees", value={"low": 150, "high": 150, "unit": "employees"}),
                                 source, PAGE, "E2", AT)
    assert dropped.value is None and notes


@pytest.mark.parametrize("excerpt, low, high, ok", [
    ("Company size 51-200 employees", 51, 200, True),
    ("1,001 to 5,000 employees", 1001, 5000, True),
    ("Company size 51-200 employees", 51, 201, False),
    ("Founded 2019-2020 with 40 employees", 2019, 2020, False),
    ("Change of +51-200 employees", 51, 200, False),
    ("Employee help line 020-200", 20, 200, False),
])
def test_range_value_must_be_written_as_a_range(excerpt, low, high, ok):
    _, source = src()
    item, notes = to_evidence(obs(excerpt, value={"low": low, "high": high, "unit": "employees"}),
                              source, excerpt, "E1", AT)
    assert (item.value is not None) == ok and bool(notes) != ok


def test_code_sets_reliability_and_freshness():
    _, official = src()
    item, _ = to_evidence(obs("We have 120 employees"), official, PAGE, "E1", AT)
    assert item.reliability == Reliability.DIRECT_PRIMARY and item.freshness == Freshness.UNKNOWN  # No window (ADR-013).
    item, _ = to_evidence(obs("We have 120 employees", kind="hiring"), official, PAGE, "E1", AT)
    assert item.freshness == Freshness.CURRENT
    item, _ = to_evidence(obs("We have 120 employees", scope="group"), official, PAGE, "E1", AT)
    assert item.reliability == Reliability.WEAK_UNKNOWN
    _, news = src("https://news.site/story")
    item, _ = to_evidence(obs("We have 120 employees"), news, PAGE, "E1", AT)
    assert item.reliability == Reliability.WEAK_UNKNOWN


def test_company_page_headcount_is_a_proxy_and_the_member_count_is_used():
    """SYNTHETIC LinkedIn page. A range stays a range; the member count is the headcount found (ADR-014)."""
    page = "Example Travel Co. Company size 51-200 employees. 187 employees on LinkedIn."
    url = "https://www.linkedin.com/company/example"
    s = session({url: page})
    s.search("q")
    s.extract([url])
    source = s.sources[0]
    rng, notes = to_evidence(obs("Company size 51-200 employees", value={"low": 51, "high": 200, "unit": "employees"}),
                             source, page, "E1", AT)
    count, _ = to_evidence(obs("187 employees on LinkedIn", value={"low": 187, "high": 187, "unit": "employees"}),
                           source, page, "E2", AT)
    assert not notes and (rng.value.low, rng.value.high) == (51, 200)
    for item in (rng, count):
        assert item.reliability == Reliability.INDIRECT_PROXY and item.inference_strength == InferenceStrength.PROXY
    bundle = build_bundle(LEAD, [rng, count], ResearchCompleteness.COMPLETE, AT, "synthetic", None)
    resolution = resolve(LEAD, bundle, AT)
    assert resolution.employees == 187 and resolution.employee_evidence == count
    assert not resolution.conflict_ids and resolution.employee_range is None  # 187 is inside 51-200: no clash.


class FakeExtractor:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    async def invoke_async(self, prompt, structured_output_model, limits):
        if self.error:
            raise self.error
        return SimpleNamespace(structured_output=self.result, stop_reason="end_turn",
                               metrics=SimpleNamespace(accumulated_usage={"inputTokens": 7, "outputTokens": 3}))


def test_extract_evidence_and_bundle():
    s = session({"https://example.com/about": PAGE, "https://example.com/team": "Team page."})
    s.search("q")
    s.extract(["https://example.com/about", "https://example.com/team"])
    result = ExtractionResult(observations=[
        obs("Example Travel Co is a \"travel-heavy\" consultancy.", kind="identity"),
        obs("We have 120 employees", value={"low": 120, "high": 120, "unit": "employees"})])
    agents = iter([FakeExtractor(result), FakeExtractor(error=RuntimeError("boom"))])
    outcome = extract_evidence(LEAD, s, AT, lambda system: next(agents))
    assert outcome.status == StageStatus.DEGRADED and len(outcome.warnings) == 1
    assert [e.evidence_id for e in outcome.evidence] == ["E1", "E2"]
    assert outcome.usage.input_tokens == 7
    bundle = build_bundle(LEAD, outcome.evidence, ResearchCompleteness.PARTIAL, AT, "synthetic", None)
    bundle.verify_sha256()
    assert bundle.missing_fields == ["footprint", "growth", "travel"]
    assert entity_match(LEAD, bundle) == EntityMatch.CONFIRMED


def test_no_identity_evidence_keeps_the_match_uncertain():
    bundle = build_bundle(LEAD, [], ResearchCompleteness.FAILED, AT, "synthetic", None)
    assert entity_match(LEAD, bundle) == EntityMatch.UNCERTAIN
    assert bundle.missing_fields == ["footprint", "growth", "headcount", "travel"]


class InvalidAPIKeyError(Exception):  # Same name as the Tavily error.
    pass


def test_refused_key_blocks_every_later_tool_call():
    s = session({"https://example.com/a": "A"})
    s.client.search = lambda q, **kw: (_ for _ in ()).throw(InvalidAPIKeyError("Unauthorized"))
    assert "error" in s.search("q")
    assert s.blocked_reason == "Tavily InvalidAPIKeyError"
    assert "unavailable" in s.search("again")["error"] and "unavailable" in s.extract(["https://example.com/a"])["error"]
    assert s.searches == 1 and s.client.extract_calls == []


def test_extract_error_name_is_kept_in_the_trace():
    s = session({"https://example.com/a": "A"}, fail=True)
    s.extract(["https://example.com/a"])
    assert s.trace[-1]["reason"] == "ConnectionError"


def test_value_must_name_its_fact_and_excerpt_must_be_substantial():
    _, source = src()
    item, notes = to_evidence(obs("parent group serves 500 customers", value={"low": 500, "high": 500, "unit": "employees"}),
                              source, PAGE, "E1", AT)
    assert item.validation_status == ValidationStatus.VERIFIED and item.value is None and notes
    short, _ = to_evidence(obs("   "), source, PAGE, "E2", AT)
    assert short.validation_status == ValidationStatus.EXCERPT_MISMATCH


def test_identity_needs_the_company_name_in_the_excerpt():
    _, source = src()
    unnamed, _ = to_evidence(obs("We have 120 employees in London.", kind="identity"), source, PAGE, "E1", AT)
    bundle = build_bundle(LEAD, [unnamed], ResearchCompleteness.PARTIAL, AT, "synthetic", None)
    assert entity_match(LEAD, bundle) == EntityMatch.UNCERTAIN


def test_pages_are_redacted_before_storage():
    s, _ = src()
    assert "jane@example.com" not in s.contents["S1"] and "[email]" in s.contents["S1"]


def test_extraction_stops_at_the_lead_token_budget(monkeypatch):
    from navan_growth.research import extraction
    monkeypatch.setattr(extraction, "BUDGET_INPUT_TOKENS", 10)
    s = session({"https://example.com/a": PAGE, "https://example.com/b": PAGE})
    s.extract(["https://example.com/a", "https://example.com/b"])
    calls = []
    outcome = extract_evidence(LEAD, s, AT, lambda system: (calls.append(1), FakeTokens())[1])
    assert len(calls) == 1 and outcome.status == StageStatus.DEGRADED and "budget" in outcome.warnings[0]


class FakeTokens:
    async def invoke_async(self, prompt, structured_output_model, limits):
        return SimpleNamespace(structured_output=ExtractionResult(observations=[]), stop_reason="end_turn",
                               metrics=SimpleNamespace(accumulated_usage={"inputTokens": 50, "outputTokens": 1}))


def test_closed_session_records_nothing():
    s = session({"https://example.com/a": PAGE})
    s.close()
    assert "error" in s.search("q") and s.client.search_calls == 0
    s.extract(["https://example.com/a"])
    assert s.sources == [] and s.contents == {}


def test_concurrent_extracts_cannot_pass_the_cap():
    import threading
    urls = [f"https://example.com/p{i}" for i in range(tools.MAX_EXTRACTS + 4)]
    s = session({u: "page" for u in urls})
    threads = [threading.Thread(target=s.extract, args=([u],)) for u in urls]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert s.extracts == tools.MAX_EXTRACTS and len(s.contents) == tools.MAX_EXTRACTS


def test_refused_url_secrets_stay_out_of_the_trace():
    s = session({})
    s.extract(["https://user:SYNTHETIC_SECRET@example.com/x?token=SYNTHETIC_TOKEN"])
    assert "SYNTHETIC" not in str(s.trace) and s.trace[-1]["reason"] == "credentials in URL"


@pytest.mark.parametrize("excerpt, kept", [
    ("Customers booked $600,000 of travel with us last year", True),
    ("Annual travel bookings of USD 600,000", True),
    ("We have a travel budget of $600,000 a year", False),          # A budget is not bookings.
    ("Bookings of $600,000 within the travel budget", False),
    ("A per diem and travel allowance of $600,000", False),
    ("Annual travel spend of $600,000", False),                     # No booking word.
])
def test_booking_gbv_needs_a_booking_word_and_no_budget_word(excerpt, kept):
    """SYNTHETIC. A booking_gbv value is kept only when the excerpt names bookings, not a budget."""
    _, official = src()
    value = {"low": 600000, "high": 600000, "unit": "USD", "period": "annual"}
    item, notes = to_evidence(obs(excerpt, kind="booking_gbv", value=value), official, PAGE, "E1", AT)
    assert (item.value is not None) == kept and bool(notes) != kept


# Site map step and entity check by code (ADR-013). SYNTHETIC pages.

SITE = {"https://example.com": "Welcome to Example Travel Co. We plan trips for teams.",
        "https://example.com/en/about": "About.", "https://example.com/about-us": "About us.",
        "https://example.com/careers": "Careers.", "https://example.com/blog/post": "Blog.",
        "https://other.example.org/about": "Other site."}


def test_seed_maps_the_site_and_extracts_the_official_pages():
    s = session(SITE)
    results = s.seed()
    assert s.client.extract_calls == [["https://example.com", "https://example.com/about-us", "https://example.com/careers"]]
    assert [r["status"] for r in results] == ["ok"] * 3 and s.home_url == "https://example.com"
    assert s.extract(["https://example.com"])["results"][0]["status"] == "already_extracted"
    assert len(s.client.extract_calls) == 1 and s.extracts == 3  # No second credit for the same page.


def test_a_failed_map_still_extracts_the_home_page():
    s = ResearchSession("example.com", FakeTavily(SITE), resolve=PUBLIC, now=lambda: AT)
    s.client.map = lambda url, **kw: (_ for _ in ()).throw(TimeoutError(30))
    s.seed()
    assert s.client.extract_calls == [["https://example.com"]]
    assert any(t["tool"] == "map" and t["status"] == "failed" for t in s.trace)


@pytest.mark.parametrize("home, confirmed", [
    ("Welcome to Example Travel Co. We plan trips for teams.", True),
    ("example.com is for sale! Buy this domain today. Example Travel Co", False),  # Parked.
    ("Welcome to Othercorp, the home of great software.", False),                  # Another company.
])
def test_entity_check_by_code_on_the_home_page(home, confirmed):
    s = session(SITE | {"https://example.com": home})
    s.seed()
    outcome = extract_evidence(LEAD, s, AT, lambda system: FakeExtractor(ExtractionResult(observations=[])))
    bundle = build_bundle(LEAD, outcome.evidence, ResearchCompleteness.COMPLETE, AT, "synthetic", None)
    assert (entity_match(LEAD, bundle) == EntityMatch.CONFIRMED) == confirmed
    if confirmed:
        item = outcome.evidence[-1]
        assert (item.evidence_type, item.reliability, item.source_url) == (
            EvidenceType.IDENTITY, Reliability.DIRECT_PRIMARY, "https://example.com")
    else:
        assert any("home page" in w for w in outcome.warnings)


# Codex review of ADR-013 (2026-12-11): regression tests. SYNTHETIC.


def test_seed_does_not_map_a_non_public_or_blocked_domain():
    s = ResearchSession("internal.example.com", FakeTavily(SITE), resolve=lambda h: ["10.0.0.1"], now=lambda: AT)
    s.client.map = lambda *a, **kw: pytest.fail("map must not be called")
    assert s.seed() == [] and s.client.extract_calls == []
    s = session(SITE)
    s.blocked_reason = "Tavily InvalidAPIKeyError"
    s.client.map = lambda *a, **kw: pytest.fail("map must not be called")
    assert s.seed() == []


def test_a_blocked_seed_makes_no_agent_call():
    s = session(SITE)
    s.client.map = lambda *a, **kw: (_ for _ in ()).throw(type("InvalidAPIKeyError", (Exception,), {})())
    outcome = run_research(LEAD, s, lambda system, sess: pytest.fail("no agent"))
    assert outcome.status == StageStatus.FAILED and s.blocked_reason


def test_lookalike_linkedin_host_is_not_a_company_page():
    assert source_type("https://linkedin.com.attacker.example/company/example", "example.com") == SourceType.OTHER


def test_a_later_search_date_reaches_a_seeded_page():
    s = session(SITE)
    s.seed()
    s.search("q")  # FakeTavily gives published_date 2026-11-01 for every page.
    assert s.sources[0].published_at == date(2026, 11, 1)


@pytest.mark.parametrize("home", [
    "Example Travel Co - example.com is for sale; make an offer",
    "This website at example.com is under construction",  # The domain, not the name.
])
def test_parked_or_domain_only_home_pages_do_not_confirm(home):
    lead = normalize([LeadSubmitEvent.model_validate_json((FIX / "lead_submit_event.json").read_text(encoding="utf-8"))
                      .model_copy(update={"company_name": "Example"})])[0]
    s = session(SITE | {"https://example.com": home})
    s.seed()
    model_identity = ExtractionResult(observations=[obs(home[:60], kind="identity")])
    outcome = extract_evidence(lead, s, AT, lambda system: FakeExtractor(model_identity))
    bundle = build_bundle(lead, outcome.evidence, ResearchCompleteness.COMPLETE, AT, "synthetic", None)
    assert entity_match(lead, bundle) == EntityMatch.UNCERTAIN


@pytest.mark.parametrize("excerpt", ["Annual bookings of 600,000 customers; support costs USD 20",
                                     "Annual bookings worth CAD $600,000"])
def test_booking_value_must_be_a_usd_amount(excerpt):
    _, official = src()
    value = {"low": 600000, "high": 600000, "unit": "USD", "period": "annual"}
    item, _ = to_evidence(obs(excerpt, kind="booking_gbv", value=value), official, PAGE, "E1", AT)
    assert item.value is None
