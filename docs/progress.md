# Progress log

Record completed milestones, blockers and deviations here (MASTER_PLAN §0).

## 2026-12-10 — Step 0: repository and access check

### Repository

- Files: `MASTER_PLAN.md`, `README.md`, `CLAUDE.md`, `data/prospects.csv`, `docs/assignment/`.
- No code yet. `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `cdk.out/` and raw artifacts.

### Local tools

| Tool | Version | Note |
|------|---------|------|
| Python | 3.14.0 | Check that Strands, the AWS CDK and other packages support 3.14. If not, use a 3.12 or 3.13 venv. |
| AWS CLI | 2.31.32 | Only the `default` profile is set. |

### Access status

| Access | Status | Note |
|--------|--------|------|
| AWS account | OK | Profile `navan-growth`, region `us-east-1`. `sts get-caller-identity` succeeded. Do not use the `default` profile: it is a different account. |
| Bedrock model access | Partial | See "Bedrock model check" below. |
| Tavily | **Blocked** | `TAVILY_API_KEY` is empty in `.env`. |
| Jev | **Blocked** | `TYPESAFE_API_KEY` is empty in `.env`. The Strands `TypeSafeDecisionModel` reads this name. The candidate confirmed that Jev access exists. |

Local configuration: `.env` (git ignores it) and `.env.example` (placeholders only).

### Bedrock model check (2026-12-10, `us-east-1`)

One Converse call per model: prompt "Reply with the single word OK.", `maxTokens` 16, `temperature` 0. Measured values from the API response.

| Model ID | Result | Tokens in/out | Latency (ms) |
|----------|--------|---------------|--------------|
| `amazon.nova-micro-v1:0` | OK | 7 / 2 | 223 |
| `amazon.nova-lite-v1:0` | OK | 7 / 3 | 340 |
| `us.anthropic.claude-haiku-4-5-20251001-v1:0` | OK | 14 / 4 | 419 |
| `openai.gpt-oss-20b-1:0` | Call OK, no text | 74 / 16 | 901 |
| `us.amazon.ergo-1.0` | OK (`maxTokens` 1024, no `temperature`) | 73 / 37 | 753 |
| `us.anthropic.claude-haiku-5-5` | **AccessDeniedException** | – | – |
| `us.openai.gpt-6-luna` | **AccessDeniedException** | – | – |

- `gpt-oss-20b` used all 16 output tokens before it gave text. It is probably a reasoning output. Not checked.
- `amazon.ergo-1.0` is a reasoning model. It rejects `temperature` (ValidationException). Its reasoning is redacted. With `maxTokens` 16 it gave only reasoning and stopped at `max_tokens`. Price, tool use and structured output: not checked.
- The denied models say "not available for this account". Access to newer models needs an AWS request.
- Bedrock also lists OpenAI models (`openai.gpt-*`). This is an option if the project changes to OpenAI (ADR-001).

### Bedrock on-demand prices (2026-12-10, `us-east-1`)

Source: AWS Price List API (`AmazonBedrock` and `AmazonBedrockFoundationModels`). USD per 1M tokens, standard tier, no cache.

| Model | Input (us. / global) | Output (us. / global) |
|-------|----------------------|-----------------------|
| Nova Micro | 0.035 | 0.14 |
| Nova Lite | 0.06 | 0.24 |
| Ergo 1.0 | 1.10 / 1.00 | 3.30 / 3.00 |
| Claude Haiku 4.5 | 1.10 / 1.00 | 5.50 / 5.00 |

- Ergo hidden reasoning tokens are part of `outputTokens` (measured: 16 of 16 tokens in the short test), so the real output cost per answer is higher than the visible text.

### Deviations

- None. The candidate considered OpenAI in place of Bedrock and decided to start with Bedrock (see `docs/decisions.md`, ADR-001).

### Next

- Phase 1: dataset profile and baseline rule check. This step needs no credentials.

## 2026-12-10 — Phase 1: dataset profile

- Added `scripts/profile_dataset.py` (standard library only). It writes `docs/dataset_profile.md`. Run: `python scripts/profile_dataset.py`.
- The profile agrees with MASTER_PLAN §3: 43 rows, 7 fields, supplied tiers 3/14/26 (Tier 1/2/3), 20 missing employee estimates, 0 missing GBV, 10 activity rows, 0 duplicate domains.
- The supplied `current_tier` and the computed §1.1 baseline agree on all 43 rows. The data has no real tier discrepancy, so the discrepancy flag needs a synthetic test case.
- 16 rows have a provisional Tier 3: the employee estimate is missing and GBV is below $100,000.
- 7 rows are within ±20% of a threshold (P-007, P-009, P-014, P-019, P-023, P-025, P-030).
- The parser read all 10 activity texts. "flat" is recorded as 0% growth.
- Phase 1 open items: `docs/research.md`, the source and classification rubrics, the policy table and the scenario review.

## 2026-12-10 — Phase 1: research

- Added `docs/research.md`: 16 sources, each marked Verified, Summary or Vendor.
- Verified: the GBTA BTI 2026 figures (S1), the GBTA x ASTA company benchmark (S2) and the Companies Act 2006 s.411 (S12).
- Main finding: in S2, 1% more employees goes with 1.10% more T&E spend, and the spend per employee changes by a factor of up to 8.6 between industries. S2 is a U.S. sample.
- No peer-reviewed lead-scoring weights were found. The system stays rule-based (§8, §9).
- Gaps: no U.K. per-employee table, no agreed cost per trip, no study of headcount estimate accuracy. The Summary sources must be opened before the presentation uses them.
- Phase 1 open items: the source and classification rubrics, the policy table and the scenario review.

## 2026-12-10 — Phase 1: rubrics and policy table

- Added `rubrics/`: `gbv_band`, `travel_intensity`, `growth`, `support_complexity`, `evidence_sufficiency`, `misalignment_risk`, `contradictions` (classifier questions) and `source_quality` (applied by the code). All are version 1.0, status proposed.
- Added `policies/routing_policy.yaml` version 1.0: the baseline rule, 10 initial rules, 4 modifiers and 6 post-signup revision rules.
- A check confirmed that the YAML parses, that the labels match MASTER_PLAN §7 and §8, that the rule IDs are unique, and that the follow-up actions are contract values.
- Deviation: a new top-level `policies/` folder (ADR-002).
- Phase 1 open item: the scenario review (expected behaviors, without preassigned outputs).

## 2026-12-10 — Phase 1: scenario review and Codex review

- Added `docs/evaluation.md`: invariants for every row, expected behaviors for 12 named cases (no preset research outputs), a deterministic check of the revision rules on the 10 activity rows, and synthetic cases.
- Added `scripts/make_split.py` and `evaluations/datasets/split.yaml` v1.0: seed 20261210, stratified by supplied tier, employee estimate present and activity present. 28 development and 15 holdout companies. The output is the same on each run. P-002 Attio is in the holdout.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 4 minutes): 7 findings, all accepted and fixed.
  - R03 caught a corrected headcount before R05, and a GBV correction before R04. Fixed with `evidence_resolution` (a dated primary value supersedes an undated estimate) and new R11 (`review` for a lower recomputed tier).
  - P02 had no evidence gates, did not use the cooldown, and could downgrade a Tier 2 that still met the employee criterion. Fixed.
  - R07 and R08 could clear `provisional`. It is now derived after the rules.
  - `scripts/profile_dataset.py` gave a non-provisional Tier 2 for missing GBV and 200 employees (MASTER_PLAN §1.1 says provisional). Fixed. The profile counts did not change, because no row has a missing GBV.
  - Some expectations in `docs/evaluation.md` ignored the rule order. Fixed.
- Policy is now v1.1. `gbv_band` and `contradictions` rubrics are now v1.1.
- Open for the candidate: absolute usage volume (P-009), travelers equal to the headcount estimate (P-018), the 40% growth threshold, and the near band above a threshold (P-007). Decide and tune on development rows only.
- Open architecture idea from Codex: build the Phase 3 decision engine as stages (eligibility, one shared tier gate for the initial decision and the revision, follow-up from all signals, derived uncertainty).
- Phase 1 status: all four tasks done. The exit items exist: `docs/research.md`, the dataset profile, the versioned rubrics and the policy table.

## 2026-12-10 — Policy v1.2 and ADR-004, ADR-005

- ADR-004: the Phase 3 decision engine is built in stages (resolve evidence, one shared tier gate, follow-up from all signals, derived uncertainty).
- ADR-005: the candidate asked the coding agent to decide the four open policy questions. Policy v1.2 adds P07 (adoption near a threshold), PM01 (travelers at or above the employee estimate) and M05 (near above a threshold). The 40% growth threshold stays, uncalibrated.
- Deterministic check on the 10 activity rows: P07 applies to P-009, PM01 to P-018. The other 8 rows keep the v1.1 result.
