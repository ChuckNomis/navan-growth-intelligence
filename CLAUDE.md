# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

This repository is a home assignment for Navan Growth: "From Signup Signals to Growth Opportunities". The candidate is Nadav Simon.

Phases 1 and 2 are done (`docs/progress.md`). The code has the domain contracts (`src/navan_growth/domain/`), the classifier interface and rubric loader (`src/navan_growth/classification/interface.py`) and the contract tests. The pipeline (parser, research, classifiers, policy engine, CLI) is Phase 3 and does not exist yet.

`MASTER_PLAN.md` is the source of truth. Read it fully before you start a milestone. This file gives only the rules that you must not break and a map of the plan. When this file and the plan do not agree, the plan is correct. Then update this file.

When you add tooling (`pyproject.toml`, tests, CDK), replace the "Planned commands" section with the real commands.

## Commands

Implemented:

```bash
pytest                     # offline unit tests; integration tests are excluded by default
pip install -e ".[dev,research]"   # research extra: Strands, Tavily (verified on Python 3.14)
pytest -m integration      # opt-in, costs money: one live Bedrock call (AWS_PROFILE=navan-growth)
python scripts/profile_dataset.py
python scripts/make_split.py
```

Planned (MASTER_PLAN §13). Record the actual syntax when you implement it:

```bash
python -m navan_growth run --scenario P-002 --provider shadow --research live
python -m navan_growth batch --dataset data/prospects.csv --provider shadow
python -m navan_growth replay --run-id <id> --post-signup
python -m navan_growth evaluate --manifest evaluations/datasets/manifest.json --research frozen
cdk synth
```

- Unit tests must run offline. Integration tests that call Tavily, Bedrock, Jev or AWS must be opt-in, because they cost money.
- Do not run `cdk deploy` or a live batch of all 43 rows without approval from the user.

## Architecture (planned, MASTER_PLAN §5, §7–§10)

The pipeline is one domain library. The local CLI and the Step Functions Lambda handlers call the same code.

```
CSV row -> split: LeadSubmitEvent | PostSignupEvent (held back)
        -> normalize + entity resolution
        -> baseline tier (deterministic)
        -> Strands agent + Tavily Search/Extract (bounded research)
        -> Bedrock extraction -> excerpt and ID validation -> EvidenceBundle (frozen)
        -> classifiers: Bedrock (authoritative) | Jev (shadow only)
        -> deterministic policy engine -> RoutingDecision
        -> artifacts/<run_id>/<scenario_id>/ (JSON + report.html)
        -> replay PostSignupEvent -> DecisionRevision
```

Planned package layout is in §14 (`src/navan_growth/{domain,ingestion,research,classification,routing,feedback,guardrails,repositories,handlers}`). Prompts go in `prompts/`. Versioned rubric YAML goes in `rubrics/`.

### Rules that span modules

- **The LLM never sets the tier.** Classifiers return rubric labels only (spend band, travel intensity, growth, support complexity, evidence sufficiency). The deterministic policy engine (§9) sets `recommended_tier`, `tier_action` and follow-up. Tier and follow-up are separate outputs.
- **Temporal isolation.** The initial research and classification must never see `navan_travel_activity_30d_post_signup`. Parse it into a separate `PostSignupEvent` and use it only in replay.
- **Missing is not zero.** Keep unknown GBV, headcount and activity as `None`. Never coerce them to 0. A missing value gives a provisional baseline, not a low one.
- **Baseline rule (§1.1), exact boundaries, Tier 1 first:**
  - Tier 1: GBV >= $500,000.
  - Tier 2: $100,000 <= GBV < $500,000, or employees >= 150.
  - Tier 3: all other companies.
  - Keep `supplied_tier` and `computed_tier` separate. Flag a difference. Do not overwrite.
- **Model output is untrusted.** Validate the schema, check that each evidence ID is in the bundle, and match each excerpt against the retrieved text. If validation fails after a bounded retry, abstain and fall back to the baseline.
- **Provider modes:** `bedrock`, `jev`, `shadow`. In `shadow`, Bedrock is authoritative and the system only records Jev. Both providers get the same frozen evidence and the same rubric.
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
