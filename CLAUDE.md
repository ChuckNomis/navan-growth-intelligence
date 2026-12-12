# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

This repository is a home assignment for Navan Growth: "From Signup Signals to Growth Opportunities". The candidate is Nadav Simon.

Phases 1, 2 and 3 are done (`docs/progress.md`). The code has the domain contracts (`src/navan_growth/domain/`), the CSV parser and event split (`ingestion/`), the §1.1 baseline (`routing/baseline.py`), the initial decision engine (`routing/decision_engine.py`), the post-signup revision (`feedback/reassessment.py`), the model (OpenAI or Bedrock) and Jev classifier adapters (`classification/{interface,model,jev,factory}.py`), the research stage (`research/{tools,agent,extraction,validation}.py`), the CLI `run`, `replay` and `report` with per-run artifacts (`cli.py`) and the HTML report (`report.py`). Live P-002 runs: `artifacts/20261210T183042Z/P-002` (prompt v1.0) and `artifacts/20261210T192312Z/P-002` (v1.1, LinkedIn company page). `batch` is implemented. ADR-013 (policy v1.3): headcount ranges count by the lower bound, dates do not matter for headcount, a site map step and an entity check by code before the research agent, and `evidence_summary.json` (`routing/explain.py`). ADR-014 (policy v1.4): the LinkedIn "Employees Now" count is the headcount found when the official site has none. ADR-015 (research prompt v1.3): a www and domain-search fallback for an empty site map, and a fill step that extracts the search results the agent did not extract. ADR-018 (policy v1.5): the largest known headcount wins, and a LinkedIn page counts by its slug. ADR-019 (rubric growth v1.1, source_quality v1.4): a hiring item from a live job page is current hiring evidence, observed open on its retrieval date (`research.tools.observed_open`); it is not a publication date. ADR-019 also: Tavily searches send `include_published_date`, `page_date` reads a labelled page date, and a job board step (one search, up to 2 extracts, research prompt v1.4, extraction prompt v1.3). ADR-020 (policy v1.6, rubric growth v1.4, source_quality v1.5 with a 180-day growth window, extraction prompt v1.4): 3 or more distinct current roles, or 2 or more distinct roles in 2 or more countries, are growth hiring; job page extraction is capped at 12 roles and 6 countries (3,000 output tokens); search trace entries keep `published_dates`; `_date` reads the RFC 2822 Tavily form; rubric growth v1.4: the classifier input has `current_hiring`, a code count of distinct current roles, and `growth_problem` sets a model `growing` on fewer than 3 roles alone to `unknown`. ADR-021: `RoutingDecision.rule_evidence` keeps the items that each rule used; `brief.why` and the report section "Why" explain each rule with its labels and sources. ADR-022 and ADR-024: the careers page from both hosts, an employee count search, and the about page as an identity check. ADR-023 (policy v1.7): R10 says when growth is unknown. ADR-025 (research prompt v1.6, extraction prompt v1.5, rubrics contradictions v1.5 and source_quality v1.7): one role with two wordings counts once, Personio and Teamtailor boards, the scope of the company's own job board by code, single job pages when a board page has no text. ADR-027 (policy v1.8): the `evidence_sufficiency` label does not block a validated headcount (R05, R11); a booking value still needs `sufficient`. ADR-016: `MODEL_PROVIDER` (`openai` default, or `bedrock`) selects the model of research, extraction and the authoritative classifier (`navan_growth/llm.py`).

**Scope (ADR-012):** local PoC only. AWS stays at the design level; Phase 4 is not built. Next: the experiment on the rows (`batch` live after approval, then `evaluate`).

`MASTER_PLAN.md` is the source of truth. Read it fully before you start a milestone. This file gives only the rules that you must not break and a map of the plan. When this file and the plan do not agree, the plan is correct. Then update this file.

When you add tooling (`pyproject.toml`, tests), replace the "Planned commands" section with the real commands.

## Commands

Implemented:

```bash
pytest                     # offline unit tests; integration tests are excluded by default
python -m venv .venv; .venv/Scripts/python -m pip install -e ".[dev,research]"   # research extra: Strands, Tavily (verified on Python 3.14)
pytest -m integration      # opt-in, costs money: one live Bedrock call (AWS_PROFILE=navan-growth)
python scripts/profile_dataset.py
python scripts/make_split.py
python scripts/final_results.py       # all 43 decisions from stored evidence; no model call
python scripts/compare_providers.py   # OpenAI against Jev from stored labels; no model call
python presentation/build.py          # the deck: presentation/dist/ and navan-growth-deck.pdf (needs Chrome or Edge)
```

CLI (reads `.env`; an exported variable wins):

```bash
python -m navan_growth run --scenario P-002 --provider shadow --research live   # costs money
python -m navan_growth run --scenario P-002 --provider openai --research frozen --from-run <run_id>
python -m navan_growth run --scenario P-002 --scenario P-009 --research off   # repeat --scenario for more rows
python -m navan_growth replay --run-id <run_id>
python -m navan_growth report --run-id <run_id>   # writes report.html again from the stored JSON; no model call
python -m navan_growth batch --provider shadow --research off                    # all 43 rows, one run ID; calls the model provider and Jev (costs money); writes artifacts/<run_id>/batch_summary.json
python -m navan_growth batch --provider shadow --research live --split development   # costs money; needs approval for a live batch
```

Planned (MASTER_PLAN §13). Record the actual syntax when you implement it:

```bash
python -m navan_growth evaluate --manifest evaluations/datasets/manifest.json --research frozen
```

- Unit tests must run offline. Integration tests that call Tavily, OpenAI, Bedrock, Jev or AWS must be opt-in, because they cost money.
- Do not run `batch` against a real provider without approval from the user: each row calls the model provider (OpenAI or Bedrock), Jev and (with `--research live`) Tavily. Do not run `cdk deploy`: AWS is out of scope (ADR-012).

## Architecture (planned, MASTER_PLAN §5, §7–§10)

The pipeline is one domain library. The local CLI and the Step Functions Lambda handlers call the same code.

```
CSV row -> split: LeadSubmitEvent | PostSignupEvent (held back)
        -> normalize + entity resolution
        -> baseline tier (deterministic)
        -> Strands agent + Tavily Search/Extract (bounded research)
        -> model extraction (OpenAI or Bedrock) -> excerpt and ID validation -> EvidenceBundle (frozen)
        -> classifiers: MODEL_PROVIDER model (authoritative) | Jev (shadow only)
        -> deterministic policy engine -> RoutingDecision
        -> artifacts/<run_id>/<scenario_id>/ (JSON + report.html)
        -> replay PostSignupEvent -> DecisionRevision
```

Planned package layout is in §14 (`src/navan_growth/{domain,ingestion,research,classification,routing,feedback,guardrails,repositories,handlers}`). `guardrails`, `repositories` and `handlers` stay at the design level (ADR-012). Prompts go in `prompts/`. Versioned rubric YAML goes in `rubrics/`.

### Rules that span modules

- **The LLM never sets the tier.** Classifiers return rubric labels only (spend band, travel intensity, growth, support complexity, evidence sufficiency). The deterministic policy engine (§9) sets `recommended_tier`, `tier_action` and follow-up. Tier and follow-up are separate outputs.
- **Temporal isolation.** The initial research and classification must never see `navan_travel_activity_30d_post_signup`. Parse it into a separate `PostSignupEvent` and use it only in replay.
- **Missing is not zero.** Keep unknown GBV, headcount and activity as `None`. Never coerce them to 0. A missing value gives a provisional baseline, not a low one.
- **Headcount evidence (ADR-013, ADR-018):** use the lower bound of a range, never the midpoint. Sources: the official site and the LinkedIn company page (a range, or the "Employees Now" member count, ADR-014). Each value is a known minimum; the largest wins (policy v1.5). A maximum ("fewer than 100 employees") is never a count; a maximum below 150 against a winning count of 150 or more is an R03 conflict (policy v1.6, ADR-020). A LinkedIn page whose slug is the domain or the company name is the lead's page. A range that spans 150 is a recommendation only (R12).
- **Baseline rule (§1.1), exact boundaries, Tier 1 first:**
  - Tier 1: GBV >= $500,000.
  - Tier 2: $100,000 <= GBV < $500,000, or employees >= 150.
  - Tier 3: all other companies.
  - Keep `supplied_tier` and `computed_tier` separate. Flag a difference. Do not overwrite.
- **Model output is untrusted.** Validate the schema, check that each evidence ID is in the bundle, and match each excerpt against the retrieved text. If validation fails after a bounded retry, abstain and fall back to the baseline.
- **Provider modes:** `openai`, `bedrock`, `jev`, `shadow`. In `shadow`, the `MODEL_PROVIDER` model (OpenAI by default, ADR-016) is authoritative and the system only records Jev. Both providers get the same frozen evidence and the same rubric.
- **Contracts:** Pydantic v2 with `extra='forbid'` and strict mode. Use `Decimal` for money, timezone-aware UTC timestamps and enums for tier, band, action and reason code. Version the prompts, rubrics and policies, and record the versions in each `RunManifest`.

## Data notes

- `data/prospects.csv` has CRLF line endings. Two headers have trailing spaces: `current_tier ` and `navan_travel_activity_30d_post_signup `. Strip them in the parser.
- GBV values are currency strings such as `"$47,000"`. Parse them to `Decimal`.
- `current_tier` is text such as `Tier 3`. It is the supplied routing, not ground truth.
- The data has 43 rows, 20 rows with no employee estimate and 10 rows with post-signup activity.
- All account figures are fictional. The company names and domains are real.

## Integrity rules (from §0, §12)

- Do not fabricate research, citations, model responses, metrics, timings, costs or cloud deployments. If a credential or access is missing, record a blocked status. Do not claim success.
- Label synthetic fixtures and illustrative outputs as synthetic or illustrative.
- Do not tune the system to force upgrades. Keep failures, abstentions and no-change cases in the results.
- Freeze evaluation labels and evidence before you compare providers. Keep development and holdout scenarios separate by company.
- Research uses company-level public sources only. Do not collect personal profiles or contact data. Do not contact the listed companies.
- Do not add a frontend, RAG or vector database, knowledge graph, MCP server or multi-agent hierarchy without a concrete requirement. Do not add LangGraph.
- Record progress, blockers and deviations in `docs/progress.md`. Record design decisions as ADRs in `docs/decisions.md`.
