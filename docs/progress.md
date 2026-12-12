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

## 2026-12-10 — Phase 2: system design and contracts

- Added `pyproject.toml` (src layout; pins `pydantic==2.12.5`, `PyYAML==6.0.3`, `pytest==9.0.3`). Phase 3 adds Strands, Tavily and boto3 after a docs check.
- Added the domain contracts: `src/navan_growth/domain/enums.py` and `schemas.py`. All models are frozen and strict, reject unknown fields, use `Decimal` for money and need UTC timestamps. The cross-field rules are in validators (tier action against tiers, potential tier, discrepancy flag, revision version chain, bundle references).
- Added the classifier interface and the rubric loader: `src/navan_growth/classification/interface.py`.
- Added synthetic fixtures (`tests/fixtures/synthetic/`, domain `example.com`) and `tests/unit/test_schemas.py`. Result: `pytest` gave 46 passed, offline.
- The contract tests check that the enums agree with `rubrics/*.yaml` and `policies/routing_policy.yaml`, and that the evaluation manifest agrees with the CSV hash, the split and the YAML versions.
- Added `docs/architecture.md` (production and PoC diagrams, sync and async paths, Step Functions states, post-signup state machine, storage, idempotency, fallback, budgets), `docs/security.md` (threat model T1–T12), `evaluations/datasets/manifest.json` v1.0 and `docs/evaluation.md` §8–§11 (manifest, labeling guide, metrics, test plan).
- Added ADR-006 (Step Functions), ADR-007 (Strands for bounded research only) and ADR-008 (provider interface).
- Fix: `rubrics/travel_intensity.yaml` guidance line 3 had an unquoted `: `, so YAML read it as a mapping, not text. The rubric loader found it. The line is now quoted. The text did not change, and no run used the old file, so the version stays 1.0.
- Finding: Pydantic strict mode accepts a JSON number for a `Decimal` field and keeps its exact digits. The contract still rejects more than 2 decimal places and currency strings. The CSV parser (Phase 3) must convert `"$47,000"` before validation.

### Not verified (all three closed later the same day, see "close the open items")

- The Strands SDK API, its version and its Python 3.14 support (ADR-007).
- The budgets in `docs/architecture.md` §10 are proposals. The cost line is calculated from list prices, not measured. The Tavily price is unknown.
- Bedrock structured-output support for these JSON schemas (MASTER_PLAN §7). Test it in Phase 3.

### Next

- Phase 3: CSV parser and split, baseline tests at the boundaries, then the policy engine, before any live call.
- Before the provider comparison: write `evaluations/datasets/labels.yaml` with the labeling guide, and freeze it.

## 2026-12-10 — Phase 2: Codex review

- Codex (GPT-6.1-Sol, high effort, read-only) reviewed the Phase 2 diff. It gave 9 findings, gaps and 2 architecture ideas. It changed no files.
- Accepted and fixed:
  1. A revision compared the tier action with the original baseline. `RoutingDecision` now has `prior_approved_tier` (required after version 1), and the tier action is checked against it.
  2. A revision action could contradict its effect. `DecisionRevision` now checks an action-to-tier-action table, approval for upgrade, downgrade and review, P01 with no change, and `follow_up_changed` against `changed_fields`.
  3. Future dates were accepted. `published_at` after `retrieved_at`, `estimate_as_of` after `as_of`, and `submitted_at` after `as_of` now fail.
  4. Nested lists stay mutable under `frozen=True`. Partly accepted: the bundle now has a content digest that it checks on load, and `verify_sha256()` for a check before each stage. Tuples in place of lists were rejected for now, because strict mode would then refuse Python lists at every caller.
  5. The manifest now requires model, prompt and all 7 rubric versions for each classifier stage that ran.
  6. The hash recipe hashed its own digest. `canonical_sha256` now excludes the digest field and sorts keys (`docs/architecture.md` §7).
  7. The labeling order could not be followed. The bundles are now frozen first and labeled in a blind pass (`docs/evaluation.md` §8).
  8. The labeling guide banned a valid R05 upgrade. Fixed: headcount cannot give a GBV band or Tier 1, but a validated count of 150 or more supports Tier 2.
  9. Grounding counted a real but irrelevant citation as grounded. It now has two parts: citation validity and claim support.
- Also fixed from the gaps: the rubric loader fails on a missing or incomplete directory and on a duplicate ID; the post-signup fixture window starts after the signup; the Route failure behavior in `docs/architecture.md` §5 and §9 now agrees; the budget says what the cost line leaves out.
- Open for Phase 3 (from the gaps): policy restrictions (no initial downgrade, no sales qualification for Tier 1, R01 provisional) go in `routing/decision_engine.py` with rule-ID tests; a mandatory pre-route check of company identity, bundle ID and hash, and values against excerpts; pending and failed idempotency states; pinning split, label and bundle hashes in the manifest at the freeze.
- Result: `pytest` gave 58 passed, offline.

## 2026-12-10 — Phase 2: close the open items

- Strands SDK verified (ADR-007): `strands-agents` 1.69.0, `strands-agents-evals` 1.13.2 and `tavily-python` 0.8.5 install and import on Python 3.14.0 in a separate venv. Pinned as the `research` extra.
- Read the decision-model API in the installed source. ADR-009 records the adapter design: Bedrock with structured output on `Assessments` (labels and evidence IDs), Jev with `TypeSafeDecisionModel`, `Uncertain` mapping, no raised exceptions.
- Bedrock schema compatibility (MASTER_PLAN §7) tested live: `tests/integration/test_bedrock_structured_output.py`, Claude Haiku 4.5, `us-east-1`, synthetic bundle. Result: pass, 6,293 input and 1,121 output tokens, about 7 s. The output is not a research result.
- **Incident:** the first live run looped. Strict Python-mode validation refused every answer (enum as string), and Strands sent the error back to the model each time. The run was stopped after about 5 minutes. CloudWatch for the last 2 hours: 81 calls, 2,525,678 input tokens, 41,485 output tokens. At the list prices that is about 3.01 USD (calculated, not from a bill). Fixes: ADR-010 (lax type conversion for model-output contracts), Strands `limits` on every call, a hard timeout on live tests, and T10 in `docs/security.md`.
- Added `result_problems` in `classification/interface.py`: the mandatory check before routing (bundle digest, company, bundle ID and hash, rubric versions, unknown or unverified cited evidence).
- Manifest: the split hash and the abstention rule are recorded. The drift test now checks the split hash, the exact rubric set and the scenario IDs.
- Architecture: idempotency states `pending`, `completed`, `failed`; the Tavily cost (8 to 16 credits for each lead, 0.06 to 0.13 USD, from the public price pages) and the measured classification call.
- Result: `pytest` gave 62 passed and 1 skipped (the live test, which needs the `research` extra). The live test passed separately.
- Phase 2 exit items: schemas validated with fixtures (done), ADRs for Step Functions, Strands and model portability (ADR-006 to ADR-010), architecture and evaluation design (done).
- Left for Phase 3, by design: the decision engine with the policy restrictions and rule-ID tests, the adapters, the excerpt match, and the URL validator.

## 2026-12-10 — Phase 2: second Codex review

- Codex (GPT-6.1-Sol, high effort, read-only) reviewed the changes after the first review. It gave 4 findings (P2), no P1. All accepted and fixed:
  1. Lax mode turned `True` into 1.0 for `provider_confidence` and `probabilities`. These numbers are now strict.
  2. A failed classifier call needed no versions. A `failed` stage now needs the same versions as `ok`.
  3. Version values could be empty. They must now be non-empty.
  4. The new bundle digest hid the reason in three negative tests. The tests now recompute the digest and check the intended error message.
- Result: `pytest` gave 64 passed and 1 skipped (the opt-in live test).

## 2026-12-10 — Phase 3, item 1: parser, entity resolution, baseline

- Added `src/navan_growth/ingestion/parsing.py`: it reads the CSV and splits each row into a `LeadSubmitEvent` and a held-back `PostSignupEvent`. Event IDs are `lead-<scenario_id>` and `post-signup-<scenario_id>`. The caller gives the simulated `submitted_at`, because the CSV has no timestamps. The post-signup window is 30 days from `submitted_at`.
- A row that fails validation goes to an error list. The other rows continue. Bad or unreadable activity text gives a post-signup record with unknown values and the raw text. It never removes or changes the lead.
- The activity parser accepts only the full grammar of the supplied text. Other text is unknown, not zero.
- Added `src/navan_growth/ingestion/entity_resolution.py`: canonical domain, and flags for a duplicate domain (not merged, entity match `uncertain`) and a duplicate event (M04). This is an input check only. Research confirms the identity (R02).
- Added `src/navan_growth/routing/baseline.py`: the §1.1 baseline. It reads the thresholds and the version from `policies/routing_policy.yaml`. `scripts/profile_dataset.py` now uses the package parser and baseline. `docs/dataset_profile.md` did not change.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 3 minutes): 4 findings, all accepted and fixed. An extra CSV field stopped the batch. Bad future text removed a valid lead. `1,50` was read as 150 employees. A loose activity search read `-5 travelers` as 5. Regression tests added.
- Open from the review: `entity_match` is `confirmed` for a unique domain before research. Codex proposes `uncertain` until research confirms the identity. Decide before the routing engine uses R02.
- Result: `pytest` gave 108 passed and 1 skipped (the opt-in live test).

## 2026-12-10 — Phase 3, item 5: initial decision engine

- Added `src/navan_growth/routing/decision_engine.py`: `decide(lead, baseline, bundle, result, rubrics, decided_at)` gives version 1 of the `RoutingDecision`. It follows ADR-004: resolve evidence, tier gate, rules R01 to R11 in policy order, then modifiers M01, M02, M03, M05 and the derived fields. The thresholds and parameters come from `policies/routing_policy.yaml` v1.2.
- M04 (duplicate event) is not in the engine. The idempotency repository returns the stored decision before the engine runs.
- Entity match change (decided by the candidate): every lead now starts with `entity_match: uncertain`. Only research can set `confirmed`. Until research exists, R02 matches every lead that has a valid classifier result.
- Contract change: new `EvidenceType.BOOKING_GBV`. Only an annual USD booking value of this type can supersede the entered GBV (R04, R11). `spend` (budget, T&E figure or proxy) never does. The extraction prompt must use the new type.
- Choices not written in the policy: a value must also have `inference_strength: direct` to supersede an input. `misalignment_risk` is derived as follows. R01 gives `unknown`. R03, R04, R05 and R11 give `likely`. R02, R06, R07, R08 or a near-threshold or discrepancy code gives `possible`. R09 alone gives `unknown`. All other cases give `unlikely`.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 6 minutes): 6 findings, all accepted and fixed with regression tests. A travel budget could trigger R04. The conflict check used the original value of the other field. An older value caused a conflict instead of being superseded. R03 gave `review` when the conflict could not change the tier. Unverified conflict operands reached the decision. Older evidence replaced a newer dated estimate.
- Open from the review (not fixed): conflicts between `corroborated_independent` values are found only if research records them; M02 uses the classifier's citations as the material evidence; `verified` checks the excerpt, not the extracted number; two values with the same date as a dated estimate do not supersede it, and they are not a conflict. Architecture ideas for later: read the rule order from the YAML; move the tier gate into a helper that P02 can use too.
- Result: `pytest` gave 149 passed and 1 skipped (the opt-in live test).

## 2026-12-10 — Phase 3, item 6 (part): post-signup revision

- Added `src/navan_growth/feedback/reassessment.py`: `reassess(prior, post, employees, assessments, revised_at)` gives a `DecisionRevision`. It implements the revision rules P01 to P07 in policy order and the modifier PM01.
- The engine now exposes `evidence_gates_pass`, the shared tier gate (ADR-004). R04, R05, R11 and P02 use the same gate.
- Contract change: `RoutingDecision.last_tier_change_at`. A tier change must set it to `decided_at`. Each later version copies it, so the cooldown holds after a version that changes only the follow-up.
- Shortcut: the PoC has no approval store. The revision compares with the prior recommended tier, and a pending recommendation counts as approved. Add an approval store with the CRM review flow.
- The 10 activity rows give the rules in the `docs/evaluation.md` §5 table. No row changes its tier.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 4 minutes): 5 findings, all accepted and fixed with regression tests. The cooldown was lost after a follow-up-only revision. A PM01 refresh task alone was not recorded. One known low count was ignored when the other count was unknown. Rounding of the annual rate could cross a threshold. A P01 revision could have a date before the prior decision.
- Open from the review (not fixed): `support_signals` is not used; the next checkpoint is always 30 days after the window; the revision rule order is in code and no test binds it to the YAML order; cancellations and net booking value have no defined meaning yet.
- Still open in item 6: the local CLI, the per-run artifacts and the HTML report.
- Result: `pytest` gave 181 passed and 1 skipped (the opt-in live test).

## 2026-12-10 — Phase 3: close the open review items

- Rule order: the engine and the revision now take the precedence from the YAML list order. A test checks that the rule IDs in the code and in the YAML are the same.
- Added `src/navan_growth/research/validation.py`: `freshness` (from the windows in `rubrics/source_quality.yaml`) and `value_in_excerpt`. The research stage will use the same functions.
- Engine: a superseding value must have its number in the excerpt and be current at the decision time. Conflicts are now found between `corroborated_independent` (and `indirect_proxy`) values too. A value with the same date as a dated estimate and a different tier is a conflict. M02 uses the cited and the rule evidence and recomputes freshness. A same-tier superseding value is in the supporting IDs. The engine refuses a baseline that does not belong to the lead.
- Revision: the next review follows the proposed checkpoints at 7, 30, 60 and 90 days after signup.
- Schemas: a domain label cannot start or end with a hyphen. `booking_gbv_usd` is net of cancellations.
- ADR-011 records the choices that the policy text does not state: booking GBV type, strict supersession, conflicts, the misalignment risk table, M02 material evidence, cancellations, support signals (not used in v1.2), checkpoints, and the approval shortcut.
- Still open, by design: the approval store (Phase 4 CRM flow); the research stage must set `entity_match` and the freshness labels.
- Result: `pytest` gave 196 passed and 1 skipped (the opt-in live test).

### Codex review of the closed items

- Codex (GPT-6.1-Sol, high effort, read-only, about 6 minutes): 7 findings. 6 accepted and fixed with regression tests:
  1. The excerpt check accepted fragments, dates and signed numbers. It now matches whole number tokens only.
  2. `booking_gbv` had no freshness window, so an old value could trigger R04. Supersession now needs "current" from a window. `rubrics/source_quality.yaml` v1.1 adds a 365-day `booking_gbv` window; the evaluation manifest records v1.1.
  3. A future publication date counted as current, and a bundle from after the decision was used. Now unknown freshness, and R01.
  4. Lower-class conflicts used the original value of the other field. `resolve` is now one path in three steps (Codex architecture idea).
  6. Checkpoints counted from the window start. `reassess` now takes `signup_at`.
  7. A recorded conflict stayed after a newer primary value resolved it. Now dropped.
- Rejected: finding 5 (a new version keeps the `decision_id`). This is the design: the pair `decision_id` and `version` identifies a version (ADR-011 item 11).
- Also from the gaps: the code checks at load time that R10 is the last initial rule and that P01 and P06 keep their places.
- Still open, recorded as gaps: the excerpt check does not bind the number to its unit or fact type ("200 bookings" passes for a headcount of 200), so the research stage must check this; ranges and proxies are conflicts only when research records them; the product-event adapter must check coverage and net value.
- Result: `pytest` gave 206 passed and 1 skipped (the opt-in live test).

## 2026-12-10 — Phase 3, item 4: classifier adapters

- Environment: the earlier research venv was gone. A project `.venv` (Python 3.14.0) now has `pip install -e ".[dev,research]"`: `strands-agents` 1.69.0, `tavily-python` 0.8.5.
- Added `prompts/classification.md` v1.0 (YAML front matter with the version).
- Added `src/navan_growth/classification/bedrock.py` (ADR-009 item 1): one Strands `invoke_async` call with `structured_output_model=Assessments` and the Strands `limits`. Model-stated confidence and probabilities are dropped with a warning (ADR-009 item 5).
- Added `src/navan_growth/classification/jev.py` (ADR-009 items 2 and 3): one `TypeSafeDecisionModel.ask` call, one question for each rubric. `unknown` is not offered; `Uncertain` maps to `unknown`, or to `insufficient` for `evidence_sufficiency`, with a warning. Its distribution is dropped, because it does not contain the mapped label. No evidence IDs.
- Added `src/navan_growth/classification/factory.py`: `classifiers(mode)` gives (authoritative, shadow). Model IDs come from `BEDROCK_MODEL_ID` and `JEV_MODEL_ID` (default `jev-latest`).
- Shared in `interface.py`: `render_input` (the same JSON for both providers: no supplied tier, no post-signup data, only verified evidence, only conflicts with verified operands; it checks the bundle digest and company first), `question_text`, `error_status`, `failed_result` and `run_with_deadline` (one total deadline of 30 s, retries included, in a separate event loop thread).
- Added the opt-in live test `tests/integration/test_classifier_adapters.py` (one Bedrock call and one Jev call on the synthetic bundle).
- Live run, approved by the candidate (2026-12-10): 2 passed in 8.4 s. Both results passed `result_problems`. The input is the synthetic example.com bundle, not research.
  - Bedrock, `us.anthropic.claude-haiku-4-5-20251001-v1:0`: status ok, 4,623 input and 864 output tokens, 7,116 ms. About 0.01 USD at the list prices in this log (calculated, not from a bill). It cited E2 for travel intensity and E1 for support complexity.
  - Jev, `jev-latest` (reported model `jev-1.14.0`): status ok, 2,226 input and 321 output tokens, 685 ms. Cost unknown. It answered `Uncertain` for evidence sufficiency (mapped to `insufficient`, with a warning). Its `provider_confidence` is a separate value, not the top probability (for example 0.98 against 0.99 for `gbv_band`).
  - The labels agreed on 3 of 7 dimensions (support complexity, evidence sufficiency, contradictions). Jev chose a label where Bedrock chose `unknown` (GBV band, growth, misalignment risk), and Jev gave `high` travel intensity where Bedrock gave `medium`. One synthetic case is not a metric.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 5 minutes): 5 findings, all accepted and fixed with regression tests. No total deadline (botocore and Strands retries could pass 30 s). `asyncio.run` failed inside a running event loop. Conflicts with unverified operands reached the model. A changed bundle reached the providers before the digest check. `MaxTokensReachedException` gave `unavailable`, not `invalid_output`. Also from its gaps: `NoCredentialsError` now gives `not_authorized`.
- Open from the review (not fixed): a failed call records no latency or partial usage; `guardrail_intervened` is not mapped to `guardrail_blocked` (Phase 4 guardrails); the token budget in `docs/architecture.md` §10 is not checked before the call; the prompt file is read from the repository tree (packaging, Phase 4); the error mapping uses exception names and message text; no test yet proves that a shadow result cannot reach the policy engine (the CLI integration test must do this).
- Result: `pytest` gave 222 passed and 3 deselected (the opt-in live tests).

## 2026-12-10 — Phase 3, items 2, 3 and 6 (part): research stage and CLI

- Added `src/navan_growth/research/tools.py`: `ResearchSession` wraps Tavily Search and Extract. The code enforces the caps (6 searches, 8 extracted URLs, 120 s), a lock on the budget, and a closed state after the deadline. `check_url` (T4): HTTPS only, no user info, port 443, public addresses only after DNS, no personal profile paths (decoded). Pages are cut at 20,000 characters, and e-mail addresses and phone numbers are redacted before a model or an artifact sees them (T9, a regex only). A Tavily key or quota error blocks every later tool call.
- Added `src/navan_growth/research/agent.py`: one Strands agent with the two tools, sequential tool execution, Strands `limits` (16 turns, 80,000 tokens) and the 120 s deadline. It returns a summary; the pages stay in the session.
- Added `src/navan_growth/research/extraction.py`: one structured Bedrock call for each page (`ExtractionResult`), with a budget of 40,000 input and 4,000 output tokens for each lead. The code checks the source ID, matches the excerpt (12 to 300 characters, whitespace, quotes and case only), checks that a value is written in the excerpt, and keeps a headcount or booking GBV value only when the excerpt names that fact. The code, not the model, sets the URL, the dates, the reliability, the freshness and the inference strength. `build_bundle` freezes the bundle and lists the missing material fields. `entity_match` confirms the identity only from a verified official-site identity excerpt that names the company or its domain.
- Added `prompts/research.md` v1.0 and `prompts/evidence_extraction.md` v1.0.
- Added the CLI (`src/navan_growth/cli.py`, `python -m navan_growth`): `run` (research `live`, `frozen` or `off`; provider `bedrock`, `jev` or `shadow`) and `replay`. It writes `artifacts/<run_id>/<scenario_id>/` (`manifest.json`, `input.json`, `baseline.json`, `research_trace.json`, `sources.json`, `extraction.json`, `evidence.json`, the assessments, `routing_decision.json`, `post_signup_revision.json`; raw pages in `raw/`, which git ignores). A run is never overwritten. Frozen mode reuses the original decision time. Only the authoritative result routes; a test shows that the Jev labels do not change the decision.
- **Live run 20261210T181402Z (P-002 Attio, shadow, research live): research blocked.** Tavily refused the key in `.env` (`InvalidAPIKeyError`: "missing or invalid API key"). The key has the right form (53 characters, `tvly-` prefix); a direct one-query check gave the same error. The pipeline fell back as designed: empty bundle, `research_completeness: failed`, Bedrock and Jev both ok on the lead fields only, decision Tier 3 keep, follow-up medium `research_review`, rules R02 and R09. Measured: research agent 5,368 input and 638 output tokens; Bedrock 4,263 and 613 tokens, 4,759 ms; Jev 1,873 and 321 tokens, 745 ms; 13,024 ms end to end. The agent made 4 searches and 6 extracts against the refused key before it stopped; the code now blocks after the first refusal. That run's manifest says `failed` for research; with the current code it is `blocked`. **Blocker:** a valid Tavily key is needed for the Phase 3 exit run.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 8 minutes): 12 findings. 11 accepted and fixed with regression tests, 1 accepted in part:
  1. A matched excerpt became a typed fact ("500 customers" as 500 employees could give R05). Now excerpt length bounds and a fact-word check for tier-moving values.
  2. Any model-labeled identity fact confirmed the entity. Now the excerpt must name the company or the domain.
  3. Concurrent tool calls could pass the extract cap. Now sequential tools and a lock.
  4. The deadline waited for a running thread. Now a daemon thread; the caller returns at the deadline, and a closed session records nothing later.
  5. Personal data reached the models and artifacts. Now e-mail and phone redaction and a decoded profile-path check. Partly: names stay; the Phase 4 guardrail PII filter is still needed.
  6. A reused run ID overwrote artifacts. Now refused.
  7. No token budget for each lead in extraction. Now a ledger.
  8. A refused URL kept its credentials in the trace. Now redacted.
  9. Frozen mode used the current time. Now the original decision time.
  10. Replay used a resolved headcount that an R01 decision had ignored. Now the input count.
  11. Missing configuration left a half-written run. Now checked before any write. (Rejected part: R01 for a configuration error. A CLI configuration error stops the run instead.)
  12. The manifest missed the research models and wrote current prompt versions on frozen runs; the trace status disagreed with the manifest. Fixed.
- Also from its gaps: a malformed URL no longer raises.
- Open from the review (not fixed): Tavily fetches pages remotely, so the redirect chain is not checked (T4 holds only for the submitted URL); DNS lookups have no timeout; no code-owned split between the first searches and the 2 follow-up queries (ADR-007 item 2); `possible_conflicts` stays free text and syndicated sources are not merged; replay reads the CSV again and does not store its hash; a failed call loses partial usage; the extracted prompts and full outputs are not stored; a registry source is `indirect_proxy` until it can be linked to the domain. Architecture idea for later: move the run orchestration from `cli.py` into one domain function that the CLI and the Lambda handlers share (ADR-006).
- Still open in item 6: the HTML report and `batch`/`evaluate` commands.
- Result: `pytest` gave 255 passed and 3 deselected (the opt-in live tests).

## 2026-12-10 — Phase 3: first live research run (P-002 Attio)

- The candidate replaced the Tavily key. A one-query check passed.
- Run `20261210T183042Z`, P-002, provider shadow, research live: all stages ok, 47.1 s end to end. The entity is `confirmed` (E4, an identity excerpt from an attio.com blog page that names Attio).
- Research: 6 searches, 3 extracts, no limit hit. Two search results were refused: `https://tips@builtin.com/...` (Tavily returned a URL with user info; the refusal is correct) and one host that did not resolve.
- Extraction: 8 items from 3 pages, 7 verified and 1 `excerpt_mismatch`. Two values were dropped because their numbers were not in the excerpts (a $125M figure, and 190 to 210 employees for "close to 200 people"). E1 and E2 (a customer's funding round and "14 open AE roles" on the home page) have scope `unknown` and `weak_unknown` reliability. No page had a publication date, so every item has unknown freshness and none can supersede an input. Missing: footprint, travel.
- Classifiers: Bedrock: evidence `insufficient`, contradictions `material` and misalignment risk `likely`, both citing E5 ("close to 200 people in the team", against the entered estimate of 24). Jev: `insufficient`, contradictions `material`, 4 of 7 dimensions `Uncertain`.
- Decision: Tier 3 keep, provisional, follow-up low `research_review`, rule R09 only. Policy v1.2 lets R09 win, and ADR-011 gives `unknown` misalignment risk for R09 alone. The classifiers' `material` contradiction did not raise the follow-up. This is a question for the Phase 5 review of the development set, not a change to make on one row (no tuning to force upgrades).
- Replay: P05 (adoption growth, +80%): confirm, follow-up changes to medium `sales_qualification`, potential tier filled, next review 2027-02-08 (simulated time).
- Measured tokens (Claude Haiku 4.5): research 11,524 in and 1,267 out; extraction 10,458 and 1,593; Bedrock classification 5,797 and 1,247 (9,048 ms). Jev 3,354 and 316 (686 ms). Calculated model cost at the list prices in this log: about 0.05 USD. Tavily: about 7 credits (6 basic searches, 3 extracted URLs), about 0.06 USD at 0.008 USD for each credit. Not from a bill.
- This meets the Phase 3 exit item "at least one real live Bedrock and Tavily run". The readable HTML report is still open.

## 2026-12-10 — Phase 3, item 6: HTML report (Phase 3 done)

- Added `src/navan_growth/report.py`: `report.html` for each scenario, built only from the JSON artifacts in the folder. It computes nothing new. Sections: decision, input and baseline, classifier labels for each provider (authoritative or shadow), the frozen evidence (facts against inference, validation status, conflicts, extraction warnings), research tool calls and sources, the post-signup comparison of version 1 and the revision, and the run record (stage status, measured tokens and latency, versions). It shows no cost. A note says that the account figures are fictional.
- All text is escaped, because model output and page excerpts are untrusted. Only `http` and `https` URLs become links. Standard library only.
- CLI: `run` and `replay` write the report. The new `report --run-id <run_id>` writes it again from the stored JSON, with no model or tool call. Reports written for the two stored runs: `20261210T183042Z` (live, replayed) and `20261210T181402Z` (research blocked).
- Codex review (GPT-6.1-Sol, high effort, read-only, about 4.5 minutes): 5 findings, all accepted and fixed with a regression test. A revision with no new decision (P01 or no change) crashed the report. An R01 decision (no authoritative provider) labeled both providers as shadow; the role now follows the provider mode, and the report says that the decision fell back to the baseline. The count of extraction attempts was labeled as extracted pages. Search errors and trace warnings were not shown. An incomplete scenario folder stopped `report` for the other scenarios; it is now skipped with exit code 1.
- Codex found no escaping or link problem. Its architecture check: the stateless JSON renderer is the correct shape.
- Open from the review (not fixed): the report reads raw JSON and does not check the hashes or the links between files; the post-signup input is not stored, so the report shows the revision but not the observed activity; source titles are not shown; there is no `evaluation.json` yet (Phase 5).
- Deviation from the §13 artifact list: conflicts are in `evidence.json`, not in a separate `conflicts.json`. `batch` and `evaluate` move to Phase 5, because they serve the experiments and a live batch of 43 rows needs approval.
- Result: `pytest` gave 257 passed and 3 deselected (the opt-in live tests).
- Phase 3 exit: one real live Bedrock and Tavily run (P-002), a readable report, offline tests pass, no hardcoded recommendations. Next: Phase 4 (AWS integration).

## 2026-12-10 — Scope change: local PoC only (deviation)

- The candidate changed the scope. The system must only run locally, so that we can see the results on the rows. AWS (Step Functions, Lambda, Guardrails, S3, DynamoDB, CDK) stays at the design level. The Phase 4 build is dropped. See ADR-012.
- The work after Phase 3 is the experiment on the rows: the `batch` command (added below), then the `evaluate` command (MASTER_PLAN §12.1, §12.2).
- Items that this change leaves at the design level: the guardrail PII filter (names on pages still reach the models), redirect checks behind Tavily, packaging of `prompts/` and `rubrics/`, the approval store.

## 2026-12-10 — LinkedIn company page in research, and the `batch` command

- `prompts/research.md` v1.1: one targeted query for the LinkedIn company page (MASTER_PLAN §6.1, §6.2). The prompt says that a company size is a range, that a member count is not a headcount, and that a search snippet is not evidence. This change comes from the plan, not from the result of a row.
- `check_url`: on LinkedIn only `/company/<name>` and `/company/<name>/about` pass. `/company/<name>/people` is an employee list, and `/posts/` and `/products/` pages are not company pages. A LinkedIn host now needs an exact `linkedin.com` suffix.
- `to_evidence`: a value from a company page has `proxy` inference strength (`rubrics/source_quality.yaml` rule 1). It cannot supersede an input, and it cannot make a tier conflict in resolution sections A and B. Before this change, a single LinkedIn count could make an `indirect_proxy` conflict that changed the tier.
- `range_in_excerpt`: a headcount range such as "51-200 employees" or "1,001 to 5,000 staff" is kept as a range. The headcount word must follow the range. Before, the number check refused a number next to a hyphen, so every LinkedIn range value was dropped. A range never supersedes (ADR-011 item 2).
- Search snippets never become evidence: extraction reads only extracted pages (`ResearchSession.contents`).
- **Live run `20261210T192312Z` (P-002 Attio, shadow, research live, prompt v1.1).** All stages ok, 50.8 s.
  - Research: 6 searches, 2 extracts (attio.com and `linkedin.com/company/attio`). The LinkedIn extract worked (1,901 characters, no login wall). `check_url` refused `linkedin.com/products/attio` and again two builtin.com URLs with user info.
  - Evidence: 7 items, all verified. From LinkedIn: E4 headcount "Employees Now: 197" (`indirect_proxy`, `proxy`, a single count, so not a range), E3 identity, E7 headquarters London, and E5 and E6, which name the founders. The 51-200 range was in the agent summary only (from a snippet), not in the evidence. Missing: travel.
  - Entity: `uncertain`. The only identity evidence came from LinkedIn, and only an official-site excerpt can confirm the entity. The attio.com home page gave only a customer's funding round and "14 open AE roles", both with `unknown` scope.
  - Decision: Tier 3 keep, follow-up medium `research_review`, rules R02 and R09. The LinkedIn count did not move the tier or make a conflict, as designed.
  - Compared with run `20261210T183042Z` (prompt v1.0): that run confirmed the entity from an attio.com blog page and gave R09 only and a low follow-up. This run used one search for LinkedIn and extracted no attio.com page with an identity excerpt. The difference comes from the agent's choice of pages, so a single run cannot show if v1.1 is better.
  - Measured tokens (Claude Haiku 4.5): research 16,290 in and 1,340 out; extraction 6,160 and 1,195; Bedrock classification 11,459 and 1,084 (9,137 ms). Jev 3,171 and 319 (1,583 ms). Calculated model cost at the list prices in this log: about 0.06 USD. Tavily: about 7 credits, about 0.06 USD. Not from a bill.
  - Caution: P-002 is a holdout row in `evaluations/datasets/split.yaml`. This run is a smoke test of the tools. Do not tune on it.
  - Open: the founder names (E5, E6) are personal data on a company page. The extraction prompt says "do not record personal information", but the model did. The regex redaction covers only e-mail addresses and phone numbers.
- Added `batch` to the CLI: all CSV rows, or `--split development|holdout` from `split.yaml`, under one run ID. A failed row is recorded and the batch continues; exit code 1 if a row failed. It writes `artifacts/<run_id>/batch_summary.json` after each row and prints one line for each row and a total line. An existing run ID is refused. Credential values are removed from error text. A degraded row (for example R01) also gives exit code 1. With `--split`, row errors of the other split are ignored. `replay` now skips an incomplete scenario folder with exit code 1.
- Codex review (GPT-6.1-Sol, high effort, read-only, about 6 minutes): 6 findings. 5 accepted and fixed with regression tests, 1 rejected:
  1. Accepted: the error text was cut before redaction, so a key prefix could stay, and only two keys were covered. Now every credential-like variable is removed before the cut.
  2. Accepted: a batch where the classifier failed on every row (R01 fallback) gave exit code 0. Now degraded rows count.
  3. Accepted: a failed batch row left a partial folder, and `replay` stopped there. Now `replay` skips it.
  4. Accepted: the range check accepted "2019-2020", "+51-200" and "020-200". Now a headcount word must follow the range, and a sign before it fails.
  5. Rejected: LinkedIn numbers in a recorded `Conflict` (section C) or in an old frozen bundle. No code writes a `Conflict` (`build_bundle` sets an empty list), and no frozen bundle before v1.1 has LinkedIn evidence. Open: if research starts to write conflicts, apply the company-page exclusion in `resolve` too.
  6. Accepted: `--split` kept row errors of the other split. Now filtered.
- Open from the review (not fixed): `check_url` checks the submitted path only (`/company/..`, `lnkd.in` aliases and redirects are not checked; ADR-012 keeps redirect checks at the design level); `source_type` reads the raw path, so an encoded `/company/` path is typed `other` (safe side); `batch_summary.json` is not written atomically; row errors are written as text, not fields; other warnings (classifier and research agent) still keep raw exception text; the research summary can repeat a snippet, and the report does not label it as non-evidence; founder names on company pages (see above).

## 2026-12-11 — Research and policy changes before the live batch (ADR-013)

- The first live batch, run `20261211T090347Z`, was stopped by the candidate during the P-001 extraction. The research was not ready. Research: status ok, 6 searches, 3 extracts (gradient-labs.ai, gradient-labs.ai/about, the LinkedIn company page). No extraction, no decision, no `batch_summary.json`. The folder stays as an example of a stopped run.
- Candidate decisions (2026-12-11): founder names on a company page are allowed (closes the open item of 2026-12-10). Headcount ranges count by the lower bound. Dates do not matter for headcount. An undated official count can supersede the estimate. Sources for a range: the official site and the LinkedIn company page. A larger research budget. See ADR-013.
- Policy v1.3: R05 and R11 use the headcount rule of ADR-013. New rule R12 (`HEADCOUNT_RANGE_SPANS_THRESHOLD`) for a range that spans 150. `rubrics/source_quality.yaml` v1.2 and `rubrics/contradictions.yaml` v1.2. `evaluations/datasets/manifest.json` gives the new versions under test.
- Research: the site map step and the entity check by code (`ResearchSession.seed`, `extraction.home_identity`). Prompts: `research.md` v1.2 (the code already extracted the official pages), `evidence_extraction.md` v1.1 (a range is low and high, never a midpoint). The budget of ADR-013 item 7.
- `booking_gbv`: the excerpt needs a booking word; budget, allowance, per diem and stipend words are refused. Before, "travel budget of $600,000" passed the word check.
- New `routing/explain.py`: `evidence_summary.json` and report section 8.

- Codex review (GPT-6.1-Sol, high effort, read-only, about 8 minutes; the first start failed at the Codex hooks screen): 11 findings, all accepted and fixed with regression tests:
  1. The site map step called Tavily Map before `check_url` and on a blocked or closed session. Now it checks first.
  2. `source_type` accepted a lookalike host such as `linkedin.com.attacker.example`. Now the host must be `linkedin.com` or end in `.linkedin.com`.
  3. A model could take one end of a range ("51 to 200 employees") as a single count and get R05. Now a single count that is inside a range in its excerpt does not count.
  4. A domain alone ("example.com is under construction") confirmed the entity. Now only the company name confirms, also in `entity_match`.
  5. The parked-page check missed "is for sale; make an offer", and a model identity item from a parked page could still confirm. Now the pattern is wider, and every item from a parked page is `weak_unknown`.
  6. A dated and an undated lower-class headcount crashed `_newest`. Now the lower-class conflict scan compares dated headcounts only.
  7. "600,000 customers ... USD 20" and "CAD $600,000" passed as an annual USD booking value. Now the value must be written as a USD amount, and another dollar currency fails.
  8. One undated count brought back older dated counts. Now the newest dated set and the undated values compete.
  9. A range clash gave review also when no value could change the tier. Now the full baseline decides.
  10. The evidence summary said "yes" for a count that is not newer than a dated estimate. Now it says "no".
  11. A page from the site map step lost the date that a later search gives. Now the search date reaches it.
  Also from its gaps: no agent call when the site map step finds a blocked key.
- Rejected from the review: a shared headcount selector for `resolve` and `explain.tier_effect` (architecture idea 1). The small fixes above close the cases; a refactor is not needed for the PoC.
- Open from the review (not fixed): redirects behind Tavily (ADR-012); the extraction token budget stops before the next page and is not a hard cap; URL aliases (slash, query) can use two extract credits; conflict operands in section C are not checked for source eligibility (no code writes a `Conflict`); short common names; Tavily Map cost and quality are not verified.
- Result: `pytest` gave 319 passed and 3 deselected.
- **Live run `20261211T103957Z` (P-001 Gradient Labs, P-009 NexGen Cloud; development rows; shadow; research live; research prompt v1.2, extraction v1.1, policy v1.3).** Both rows: all stages ok, exit code 0. 76 s and 90 s.
  - P-001: Tavily Map gave 21 URLs. The site map step extracted the home, about and careers pages. The agent used all 10 searches but only 1 extract (the LinkedIn company page). Evidence: 26 items, 2 `excerpt_mismatch`. The entity is `confirmed` (E26, the identity item that code makes from the home page). E10 "grown to over 40 employees" (official, undated) superseded the estimate of 21: same tier. LinkedIn gave "Employees Now: 57", a member count, correctly not used. Classifiers: evidence `insufficient` (Bedrock and Jev). Decision: Tier 3 keep, low `research_review`, R09. Missing: growth, travel.
  - P-009: Tavily Map gave 0 URLs on the official domain, so only the home page was seeded. The agent extracted LinkedIn, the Greenhouse job board and an official news page. Evidence: 27 items, 3 `excerpt_mismatch` (2 from Greenhouse). The entity is `confirmed`. LinkedIn gave "Employees Now: 117" (member count, not used). Bedrock: growth `growing`, evidence `partial`; Jev: `insufficient`. Decision: Tier 2 keep, potential Tier 1, high `sales_qualification` (R06, M01: entered GBV $460,000 is near $500,000). Missing: travel.
  - Neither LinkedIn page had a "Company size" range in the text that Tavily returned (checked in the raw pages). So the range rule of ADR-013 had no input on these rows.
  - "over 40 employees" became a single value of 40. It is a lower bound. Here it does not change the tier, but with an estimate of 150 or more it could give a wrong R11 review. Open.
  - The identity excerpt that code makes can start in the middle of a word (cosmetic).
  - Measured tokens (Claude Haiku 4.5), P-001: research 30,655 in and 1,552 out; extraction 25,494 and 4,341; Bedrock classification 9,303 and 1,420; Jev 6,782 and 318. P-009: research 27,424 and 1,759; extraction 21,955 and 5,871; Bedrock 9,528 and 1,807; Jev 7,103 and 324. Calculated model cost at the list prices in this log: about 0.11 USD for each row. Tavily: about 12 to 15 credits for each row (10 basic searches, 2 to 4 extract calls, 1 map call; the map price is not verified), about 0.10 to 0.12 USD. About 0.22 USD for each row in total. Calculated from tokens and credits, not from a bill.
- Candidate decisions after this run: "over 40 employees" stays 40, used as a minimum and a realistic number (no change). The LinkedIn "Employees Now" member count is the headcount found when the official site gives none (ADR-014, policy v1.4). The engine now also checks the employee word in a stored excerpt. On the stored bundles of this run (offline, no model call): P-001 keeps the official 40 (E10); P-009 uses LinkedIn 117 (E11), and its GBV of $460,000 keeps Tier 2. No decision changes. `pytest`: 321 passed, 3 deselected.

## 2026-12-11 — The site map fallback and the fill step (ADR-015)

- Commit `443e937`: the ADR-013 and ADR-014 work, the live run `20261211T103957Z` and the stopped run `20261211T090347Z`.
- Candidate decision: build both research fixes. See ADR-015.
- `ResearchSession.seed()`: an empty or failed map of `https://<domain>` gives a map of `https://www.<domain>`, then one search limited to the domain. New `ResearchSession.fill()`, called by `run_research` after the agent, also on an agent error. Prompt `research.md` v1.3.
- Tests: 6 new offline tests in `tests/unit/test_research.py`. One old test now also makes the fallback search empty. `pytest`: 327 passed, 3 deselected.
- Codex review of ADR-014 and ADR-015 (GPT-6.1-Sol, high effort, read-only, about 5 minutes): 4 findings, all accepted and fixed with regression tests:
  1. "Employees Now: 24 and 500 followers" gave 500 as a headcount: the word check and the number check were separate. Now `count_in_excerpt` needs the number next to the headcount word.
  2. An official careers page count is `indirect_proxy` (a job posting by its URL), so a LinkedIn count won over it. Now an official careers page count is an official value.
  3. "51—200 employees" (em dash) and "51 to 200 full-time employees" were not ranges, so a single 200 gave R05. Now `_RANGE` knows them.
  4. The www map did not check the deadline or a closed session. Now `_map` checks it.
  Also accepted from its gaps: the research prompt and MASTER_PLAN §6 now state the ADR-014 rule; a test for a failed first LinkedIn page in the fill step. Accepted architecture idea: the shared headcount check in `research/validation.py` (finding 1).
- Open from the review (not fixed): `source_type` finds a job page by a substring ("jobs", "careers"), so the fill step can extract a news page such as /jobs-report as a job posting (cost only; it stays `indirect_proxy`). No test runs a tool thread that lives after an agent timeout. Redirects behind Tavily (ADR-012).
- Result: `pytest` gave 339 passed and 3 deselected.
- Commit `ecff803`: ADR-015 and the fixes from the Codex review.
- **Live run `20261211T111653Z` (P-001, P-009; development rows; shadow; research live; research prompt v1.3, policy v1.4).** Both rows: exit code 0; the extraction stage is `degraded` on both.
  - P-001: map 21 URLs; 10 searches; 14 pages, 10 from the fill step. Evidence: 58 items (26 before), 1 `excerpt_mismatch`. The official "over 40 employees" (E10) wins. The fill step took low-value pages: two guides, `llms-full.txt`, and three aliases of the careers page (www, query strings). LinkedIn gave "Employees Now: 0" (E26) on a different company page URL (`/company/gradient-labs`, before `/company/gradientlabs`). Decision: Tier 3 keep, potential Tier 2, medium `sales_qualification` (R06, R07, R09); before: low `research_review` (R09).
  - P-009: map 0 URLs on `https://nexgencloud.com` and on `https://www.nexgencloud.com`. The domain search found the about and careers pages. 10 searches (1 by the fallback); 14 pages, 5 from the fill step. Evidence: 44 items (27 before). LinkedIn "Employees Now: 117" (E40). Decision: unchanged, Tier 2 keep, potential Tier 1, high `sales_qualification` (R06, M01).
  - **Problem:** the extraction output budget (8,000 tokens) stopped the extraction after about 6 to 7 pages: 7 pages skipped on P-001 (S8 to S14), 8 on P-009 (S6 to S13). The fill step paid Tavily credits for pages that no model read. The P-009 skipped pages include the funding news and two Greenhouse jobs.
  - **Problem:** a headcount of 0 ("Employees Now: 0") passes the engine checks. Here the official count wins. Without an official count, 0 with an estimate of 150 or more gives an R11 review.
  - Measured tokens (Claude Haiku 4.5), P-001: research 30,443 and 1,693; extraction 37,132 and 8,659; Bedrock 35,083 and 1,538; Jev 13,948 and 316. P-009: research 28,120 and 1,831; extraction 35,074 and 9,254; Bedrock 12,970 and 1,861; Jev 10,485 and 324. Calculated model cost: about 0.18 USD (P-001) and 0.15 USD (P-009). Tavily: about 14 to 17 credits for each row, about 0.11 to 0.14 USD (the map price is not verified). About 0.28 to 0.30 USD for each row. Calculated from tokens and credits, not from a bill.
- Candidate decision after this run: fix the two problems. The extraction budget is 100,000 input and 16,000 output tokens. The fill step skips page copies and files and takes about, careers, locations and press pages first. A single headcount of 0 is refused (a range from 0 stays). ADR-015 item 5. `pytest`: 342 passed, 3 deselected.
- Codex review of these fixes (GPT-6.1-Sol, high effort, read-only, about 4 minutes): 3 findings, all accepted and fixed with regression tests: (1) the page copy key made the path lower case, so a failed /Careers blocked a good /careers; (2) a search date did not reach a seeded page through a www or query copy; (3) the lower-class conflict scan still accepted a count of 0. Accepted from its gaps: a file with an end slash (`/llms-full.txt/`) passed the file check; 16,000 output tokens can still skip pages (P-009 used about 1,850 a page), so the output budget is 24,000.
- Open from the review (not fixed): the budget stops before the next page and is not a hard cap; the seed step and the agent can still extract page copies (only the fill step checks copies); a failed apex page blocks its www copy in the fill step; prefix matching takes paths such as /company-icons as seed kinds; LinkedIn typing does not decode the path (`/%63ompany/`). `pytest`: 345 passed, 3 deselected.
- **Live run `20261211T113104Z` (P-001, P-009; development rows; shadow; research live; budget 100,000 and 24,000 tokens).** Exit code 0. No page was skipped by the extraction budget.
  - P-001: 14 pages (10 from the fill step), 82 evidence items, 4 `excerpt_mismatch`. One page gave no valid extraction (S8, `limit_turns`), so the extraction is `degraded`. "Employees Now: 0" (E25) lost its value, as intended. Decision: Tier 3 keep, potential Tier 2, medium `sales_qualification` (R06, R07).
  - P-009: 14 pages (5 from the fill step), 86 evidence items, 16 `excerpt_mismatch`. **The Bedrock classifier failed** (`invalid_output`: stop reason `limit_total_tokens`). Its token limit is 30,000 (`classification/bedrock.py`), and the larger bundle gave 39,363 input tokens. The pipeline fell back as designed: R01 degraded, Tier 2 keep, low `research_review`. Jev was ok (shadow only). The official culture page says "92 Teammates" (E70): "teammates" is not a headcount word, so the value was refused (fail closed). "Headcount 50" from landed.jobs was refused (not an eligible source).
  - Measured tokens, P-001: research 30,443 and 1,693; extraction 68,524 and 15,549; Bedrock 43,598 and 1,530; Jev 18,870 and 319. P-009: research 28,120 and 1,766; extraction 90,750 and 20,462; Bedrock 39,363 and 532; Jev 17,068 and 325. Calculated model cost: about 0.26 USD (P-001) and 0.29 USD (P-009). With Tavily (about 0.11 to 0.14 USD), about 0.37 to 0.43 USD for each row. Calculated from tokens and credits, not from a bill.

- Candidate decisions after this run: the Bedrock classifier limit change is not decided yet. Change of plan: OpenAI is the model provider; Bedrock stays (ADR-016).

## 2026-12-11 — OpenAI as the model provider (ADR-016)

- New `navan_growth/llm.py`: `MODEL_PROVIDER` (`openai` or `bedrock`) and one model factory for the research agent, the extraction and the classifier. `classification/bedrock.py` is now `classification/model.py` (`ModelClassifier`). New provider mode `openai`; `shadow` uses the `MODEL_PROVIDER` classifier. The CLI checks `MODEL_PROVIDER`, the model ID and `OPENAI_API_KEY` before it writes anything. `pyproject.toml`: `strands-agents[openai]` (openai 3.66.0 installed).
- Tests: the offline tests use synthetic models only. `pytest`: 349 passed, 3 deselected. No OpenAI call yet: `.env` has no `OPENAI_API_KEY` or `OPENAI_MODEL_ID`.
- Codex review of ADR-016 (GPT-6.1-Sol, high effort, read-only, about 5 minutes): 2 findings, both accepted and fixed with regression tests: (1) the classifier, the Jev adapter and the research agent wrote the raw provider error text, which can hold a part of an API key; now `scrub` (moved from `cli.py` to `classification/interface.py`) removes every credential value first; (2) `MODEL_PROVIDER=jev` passed the check and then failed with a `KeyError`; now only `openai` and `bedrock` pass. Accepted from its gaps: a model ID or key of spaces only is missing; the old missing-model test selects Bedrock explicitly. Its architecture view: the current shape is right for the PoC.
- Open from the review (not fixed): no offline test runs a full OpenAI artifact, report and replay path (the CLI tests use Bedrock fakes); `config.model_provider` names the selector also when `--provider bedrock` or `openai` selects the other classifier; no test builds the OpenAI request; a live OpenAI call is not done yet. `pytest`: 354 passed, 3 deselected.
- Candidate decisions: the model is `gpt-6-luna` (the OpenAI model list of the account has `gpt-5.6-luna` and `gpt-6-luna`). The classifier token limit is 100,000 (was 30,000).
- Live smoke call (one classification of the SYNTHETIC fixture lead and bundle, `gpt-6-luna`): status ok, 7,059 input and 805 output tokens, 8,820 ms. The model accepted `temperature` 0 and `max_completion_tokens`. Strands warned: on the Chat Completions API this model accepts tools only with reasoning off, so Strands sends `reasoning_effort='none'`; `OpenAIResponsesModel` keeps reasoning. The cost is not calculated: the price of `gpt-6-luna` is not recorded in this log.


## 2026-12-11 — A sales summary at the top of the report

- `report.html` now starts with "Summary for sales" (`src/navan_growth/brief.py`). Code writes it from the stored decision, the revision and the verified evidence. No model writes it.
- It gives what we found and what to do in plain words, a "Worth knowing" list, and the key evidence by topic (cited by the authoritative classifier, the strongest sources first, at most 3 for each topic).
- A verified headcount that does not agree with the form is shown as information only. It does not change the decision. Example: P-007 (run `20261211T120250Z`): the form says 155 employees; LinkedIn says 79.
- Known limit: the summary shows what the classifier cited. In run `20261211T120101Z` (P-001), gpt-6-luna cited items about a different company (Gradient AI, Pittsburgh: E24, E76, E78), and they appear in the summary.

## 2026-12-11 — ADR-017: correct company, travel type, classifier reasoning

- Code: the off-domain name check (`research/extraction.py`), extraction prompt v1.2, the OpenAI classifier on the Responses API with reasoning `low`, entity-only items in the sales summary, and 4,000 output tokens for the research agent. Tests: `tests/unit/test_llm.py`, new cases in `test_research.py` and `test_brief.py`.
- Check: P-001 frozen with reasoning (run `20261211T122548Z`): status ok, 6.8 s.
- Live run `20261211T122603Z` (development rows P-003, P-005, P-010): all three keep Tier 2. P-010 gets potential Tier 1 and a sales follow-up (R06, R08). The research agent stopped at the 2,000-token limit in P-010 (research `degraded`). That run is before the 4,000-token fix.
- After the Codex review: items of `unknown` scope no longer reach the classifiers and cannot be cited (`classification/interface.py`, `usable`). The home-page text cannot close its prompt tag. Frozen run again with the final code: `20261211T123922Z` (the same decisions as `20261211T122603Z`).

## 2026-12-11 — Live batch on the development split, and ADR-018

- Live batch `20261211T130534Z` (`--provider shadow --research live --split development`, approved by the candidate): 28 rows, 0 failed. All 28 rows `keep`. Potential tier: P-010 (2 to 1), P-013 (3 to 2), P-019 (R12, range 51-200). R02 entity uncertain: P-016, P-023, P-024, P-039.
- Problems found: LinkedIn counts with scope `unknown` were not used (P-025, P-026, P-020); an official count hid larger values (P-020); one research message in P-019 hit `max_tokens` (about 206 parallel searches), but the summary counted the row `ok`; one extraction in P-001 was truncated. OpenAI and Jev agree on 2 of 28 `evidence_sufficiency` labels.
- Fix: ADR-018, policy v1.5. Offline check on the stored bundles: P-025 and P-026 now resolve to 172 and 176 employees (Tier 2), and P-020 to 201. With the stored OpenAI results, no decision changes: the evidence gate needs `sufficient`, and OpenAI gave `partial`. Gate decision (candidate): a code-validated headcount passes with `partial`. Codex review (gpt-6.1-sol, high): four findings accepted and fixed (excerpt_count checks, recorded headcount conflicts, one scope rule for the classifier input, contradictions rubric v1.4). Offline preview with the stored OpenAI labels (illustrative): P-026 upgrade to Tier 2 (R05), P-007 R11 review, P-025 blocked by `material`. 388 offline tests pass. Next: a new live batch, because the stored classifier results used rubric v1.3 and did not see the LinkedIn items.
- Personal data: the candidate accepts names on company pages (for example an employee spotlight on the official blog). No filter added. Personal profile URLs stay refused.
- Frozen batch `20261211T143950Z` (evidence of `20261211T130534Z`, new classifier calls, policy v1.5, rubric `contradictions` v1.4, approved by the candidate): 28 rows, 0 failed, 0 degraded. 26 keep, 1 upgrade, 1 review. P-026 upgrade to Tier 2 (R05, LinkedIn 176, human approval). P-007 R11 review (LinkedIn 79, estimate 155). P-025 stays Tier 3: OpenAI gives `contradictions: material` (2026 statement "fewer than 100" vs FY2023 "over 700"). OpenAI `evidence_sufficiency`: 27 partial, 1 insufficient. OpenAI and Jev agree on 1 of 28 sufficiency labels and 20 of 28 contradictions labels.

## 2026-12-11 — ADR-019: a live job page is current hiring evidence

- Root cause of growth `unknown` (26 of 28 rows): 0 of 1,812 verified items in `20261211T130534Z` have a publication date, so every item has freshness `unknown`, and rubric `growth` v1.0 uses only dated evidence.
- Fix 1: `research.tools.observed_open`, `observed_open_on` in the classifier input, the report freshness column, rubric `growth` v1.1 and `source_quality` v1.4. No schema change: the stored bundles keep their digest. Offline check: 69 usable hiring items in 18 rows of `20261211T130534Z` get an observed date. `pytest`: 398 passed, 3 deselected.
- Frozen batch `20261211T152543Z` (evidence of `20261211T130534Z`, rubric `growth` v1.1, approved by the candidate): 28 rows, 0 failed, 0 degraded. 25 keep, 2 upgrade, 1 review. Against `20261211T143950Z`: OpenAI growth `unknown` 26 to 22 rows, `growing` 1 to 5 (P-005, P-010, P-016, P-029, plus the old one). New R06 (potential Tier 1): P-005, P-029; new R06 on P-016. P-010 and P-016 cite job pages observed open. Sufficiency: 28 partial (P-039 was insufficient).
- Not from fix 1: P-025 is now an upgrade to Tier 2 (R05, LinkedIn 172): OpenAI gave `contradictions: minor` on the same evidence where the earlier run gave `material`. The contradictions rubric did not change, so this is classifier variance. Human approval stays required. P-005 cites undated revenue-growth items for `growing`, against the rubric "Use only dated evidence".
- Fix 2 (ADR-019 items 5, 6): every Tavily search sends `include_published_date=True` (the docs say only `news` returns the date by default), and `page_date` reads a labelled page date by code. Fix 3 (item 7): the job board step, research prompt v1.4, extraction prompt v1.3. These act only in a new live run. `pytest`: 421 passed, 3 deselected.
- Codex review of ADR-019 (gpt-6.1-sol, high, read-only, about 6 minutes): five findings, all accepted and fixed with regression tests (ADR-019 item 8). The frozen batch `20261211T152543Z` used the wider rule before the review (69 items); the final rule gives 54 items in 16 rows. P-016 cited Ashby and landed.jobs items that no longer get a date. All 103 stored reports render. `pytest`: 435 passed, 3 deselected.
- Live batch `20261211T155824Z` (`--provider shadow --research live --split development`, approved by the candidate, all ADR-019 changes): 28 rows, 0 failed, 7 degraded (extraction). 26 keep, 1 upgrade (P-025 to Tier 2, R05, OpenAI `contradictions: none_detected`), 1 review (P-007, R11). R06: P-004 (potential Tier 2), P-009 and P-010 (potential Tier 1). OpenAI growth: 26 unknown, 2 growing. Verified items: 1,944; 20 dated (0 before); 110 observed open; the job board step found 10 boards in 9 rows.
- Regression from extraction prompt v1.3: 13 pages hit the 2,000-token extraction output limit (1 in `20261211T130534Z`), 11 of them job pages. A board, or one Greenhouse job page with the board list, has 30 or more roles, and the prompt asks for one item per role. P-026 lost its LinkedIn headcount upgrade and P-041 lost most of its roles.
- Publication dates: only 2 of 334 retrieved pages have a date. `include_published_date` gave almost no dates. The cause is not known: the trace does not keep the Tavily date of a search result.
- OpenAI keeps growth `unknown` where it sees current open roles: "current open roles do not establish growth hiring" (P-023, P-005). The rubric does not say when open roles are growth hiring.

### 2026-12-11: live batch `20261211T200626Z` after ADR-020 (development split, shadow, live research)

- 28 rows, 0 failed, 5 degraded (extraction). Keep 27, review 1 (P-007, R11), upgrade 0.
- Compared with `20261211T155824Z`: extraction failures 13 to 5 pages. Growth `growing` 2 to 6 (P-003, P-004, P-010, P-019, P-021, P-041); P-009 changed from `growing` to `unknown`. R06 potential tier: P-003 and P-010 (Tier 1), P-004 and P-019 (Tier 2). Verified items 1,944 to 1,977; hiring items 296 to 247 (the cap). 277 `missing_information` notes are kept.
- P-025 has no upgrade now: the bundle has LinkedIn 172, an official 2024 gender pay report 632, "fewer than 100" (2026) and "over 700". OpenAI contradictions `material`, so the contradictions gate stops the upgrade.
- Bug found by the new trace: Tavily gives `published_date` in RFC 2822 form (`Thu, 09 Jul 2026 00:00:00 GMT`). `research.tools._date` reads only ISO dates, so the date is lost. 116 of 339 extracted pages had a Tavily date; only 3 sources kept a date. Not fixed yet.

### 2026-12-11: date fix (ADR-020 item 4) and live run `20261211T211119Z` (P-003, P-005, P-007, P-010, P-041)

- `_date` reads RFC 2822 (the Tavily search form). Codex review: one finding (`OverflowError` on a huge year), fixed. 447 offline tests pass.
- Dated pages: 0 of 65 in `20261211T200626Z`, 36 of 65 now. Verified items with freshness `current` 47, `stale` 61 (all `unknown` before).
- Growth `growing` to `unknown` in P-003, P-010, P-041. P-041: the dated growth items are from 2025 (stale). P-003: 5 verified hiring items dated within 90 days, in Boston and London; rubric growth v1.2 says that is growth hiring, but OpenAI wrote "only two have published dates within 90 days". The classifier does not apply the rule. Open.
- P-010 keeps R06 (potential Tier 1) from `travel_intensity: high`, not from growth. P-010 contradictions changed from `none_detected` to `material`.
- Tier actions are the same as in `20261211T200626Z`: keep 4, review 1 (P-007). No upgrade.

- 2026-12-12: ADR-020 items 5 and 6: the classifier input has `current_hiring`, a code count of distinct current roles (rubric growth v1.3). Codex review: three findings, all fixed. 448 offline tests pass. Not yet run against a model.
- 2026-12-12: frozen run `20261211T221702Z` (evidence of `20261211T211119Z`; P-003, P-005, P-007, P-010, P-041; approved). OpenAI growth: P-003 `unknown` to `growing` (3 roles, R06 potential Tier 1; Jev also `growing`); P-010 `unknown` to `growing` (10 roles; R06 was already there from travel); P-005 and P-041 stay `unknown` (0 and 1 role). P-007 `unknown` to `growing` on 2 roles only (E12, E13, no location), against rubric v1.3; its own note says two roles do not meet the rule. R06 now also fires for P-007 (tier action stays review, R11). Classifier error, open. P-010 contradictions changed from `material` to `unknown` on the same evidence. Tier actions: no change, no upgrade.
- 2026-12-12: ADR-020 item 7: `growth_problem` sets a model `growing` on fewer than 3 roles alone to `unknown` (rubric growth v1.4). Codex review: one documentation finding (Jev also unchecked in the `jev` mode), fixed. 452 offline tests pass.
- 2026-12-12: frozen run `20261211T222718Z` (evidence of `20261211T211119Z`, 5 rows, approved). P-003 `growing` (3 roles, R06 potential Tier 1). P-007 `unknown`: the model chose it this time, so the new check did not fire (no warning in any row). P-010 `growing` (R06) and now also R11 (tier action review); its contradictions label is `none_detected` (`material` in `211119Z`, `unknown` in `221702Z`, same evidence). P-005 and P-041 stay `unknown`. No upgrade. The classifier is not stable on contradictions: open.
- 2026-12-12: commit `2a65506` (code, tests, docs; run artifacts not committed).
- 2026-12-12: stability test, 3 frozen runs with the same code and evidence (`20261211T222718Z`, `20261211T223255Z`, `20261211T223318Z`; evidence of `20261211T211119Z`; 5 rows; approved). OpenAI: 6 of 35 row-label pairs changed (contradictions 2 rows; gbv_band, travel_intensity, growth, misalignment_risk 1 row each). Jev: 6 of 35 (travel_intensity 2, evidence_sufficiency 2, gbv_band 1, contradictions 1). Tier action and potential tier: the same in all 3 runs for all 5 rows. Rules: P-007 R06 in 1 of 3 runs (OpenAI growth `growing` on E12, E13 and E68, an undated growth item: `growth_problem` lets any non-hiring citation pass); P-010 M02 in 1 of 3 runs. Open: a cited non-hiring item should be current to pass the check.
- 2026-12-12: `growth_problem`: a cited non-hiring item passes only when `current`. On the stored results, P-007 (`223318Z`) becomes `unknown`; P-003 and P-010 keep `growing`. Codex review: `growth` had no freshness window; `source_quality` v1.5 adds 180 days. 456 offline tests pass. Not committed.
- 2026-12-12: commit `72babba`. Live run `20261211T224146Z` (P-004, P-009, P-019, P-021, P-025; approved). Dated pages 24 of 63 (0 of 59 in `200626Z`). Growth items now get `current` (6) and `stale` (21). Growth: P-004 `growing` to `unknown` (2 roles; the model applied the rule itself, R06 gone); P-009 `unknown` to `growing` (13 roles, R06 potential Tier 1); P-019 `growing` (7 roles in UK, US, Germany; R06 potential Tier 2; R12 gone, M02 new); P-021 `growing` (Tier 1, no change). `growth_problem` did not fire. P-025: upgrade to Tier 2 (R05, LinkedIn 172, needs human approval): contradictions `minor` on the same three headcounts (172, "fewer than 100" in the 2026 statement, "over 700") that gave `material` in `200626Z`. Classifier instability decides the upgrade: open.
- 2026-12-12: ADR-020 items 8 and 9 (policy v1.6): a maximum below 150 against a winning count of 150 or more is an R03 conflict by code; a maximum is never a count. Codex review: four findings, all fixed. 468 offline tests pass. Frozen run `20261211T230133Z` (evidence of `20261211T224146Z`, 5 rows, approved): P-025 upgrade to review (R03 before R05; E2 LinkedIn 172 and E12 "fewer than 100"). The other 4 rows keep the same decisions as in `224146Z`. Not committed.
- 2026-12-12: commit `02dfae4`. Live run `20261211T230543Z` (P-001, P-013, P-020, P-026, P-034; approved). P-026: upgrade to Tier 2 (R05, LinkedIn `retail-merchant-services` "Employees Now: 176", slug is the company name; no maximum below 150; needs human approval); the batch before lost this item to an extraction failure. P-020: growth `growing` (5 current roles), R06 potential Tier 1, M02. P-013: entity confirmed now (R02 gone), R07. P-001: 9 of 14 extracts failed (Tavily "Failed to fetch url", one 404), so 5 pages; R10, M02. P-034: keep, R09, extraction degraded. `growth_problem` did not fire.
- 2026-12-12: ADR-021: the report explains each matched rule with its labels and sources (`rule_evidence`, `brief.why`). 470 offline tests pass. Not committed.
- 2026-12-12: ADR-021 Codex review: five findings, all fixed. 471 offline tests pass. Demo, no model call: the 5 decisions of `20261211T230543Z` computed again from the stored bundles and OpenAI results give the same decisions with `rule_evidence`; reports rendered to the scratchpad only (run folders not changed). Not committed.
- 2026-12-12: commit `4890f81` (ADR-021). Live batch `20261211T234602Z` (`--provider shadow --research live --split development`, approved by the candidate): 28 rows, 0 failed, 6 degraded (extraction). 25 keep, 1 upgrade (P-026 to Tier 2, R05, needs human approval), 2 review (P-025 R03, P-007 R11). R06: P-003, P-009, P-010, P-020 (potential Tier 1), P-011 (potential Tier 2). P-019 lost R06: the `www` careers page with the 7 roles was not retrieved.
- 2026-12-12: ADR-022: the careers page from both hosts. Live runs of P-019 (3, approved): `20261212T083543Z`, `20261212T083716Z`, `20261212T083830Z`: all 3 found the 7 roles, growth `growing`, R06 potential Tier 2. These runs are before the review fixes. Codex review: four findings, all fixed; 479 offline tests pass. No live run after the fixes. Open: CloudNC has two LinkedIn URLs (114 employees, or only the range 51-200) and the agent selects which one to read, so R12 changes between runs. Open: R10 is not provisional when no growth evidence was found. Not committed.
- 2026-12-12: commit `a26db6d` (ADR-022). ADR-023 (policy v1.7): R10 on Tier 2 or 3 with unknown growth adds `GROWTH_UNKNOWN` and the risk `unknown`. The LinkedIn page choice stays (known limit). The 28 decisions of `20261211T234602Z` computed again from the stored evidence and OpenAI results (no model call, run folder not changed): 6 rows change (P-005, P-019, P-023, P-029, P-035, P-036); no tier, follow-up or `provisional` changes. Codex review: one finding, fixed. Not committed.
- 2026-12-12: commit `40a40f2` (ADR-023). Live run `20261212T091452Z` (P-003, P-004, P-005, P-009, P-011, P-019, P-020, P-025; approved): 0 failed, 1 degraded (P-019, extraction; 6 of these rows were degraded in `20261211T234602Z`). P-019: R06 again, potential Tier 2. P-003: R02 (the home page text has no company name). P-025: review to upgrade (the agent did not find the 2026 statement "fewer than 100 employees"). P-009: the search date 2024-11-27 made the careers roles stale (20 to 1 counted); same decision. The other rows keep the same tier, potential tier and follow-up.
- 2026-12-12: ADR-024 (research prompt v1.5, source_quality v1.6): the employee count search, the about page identity check, no search date for a page that lists roles. Codex review: three findings, all fixed; 502 offline tests pass. Replay on the stored pages (no model call, before the review fixes): P-003 confirmed, P-009 12 roles, P-005 3 roles (was 0). Live runs of P-025 (3, approved): `20261212T100033Z`, `20261212T100218Z`, `20261212T100343Z`: all 3 found the 2026 statement and gave review (R03). The contradictions label was `material`, `minor`, `minor`: the code check (policy v1.6) gave R03 in the last two. P-003, P-005 and P-009 have no live run with ADR-024 yet. Not committed.
- 2026-12-12: commit `e80e79a` (ADR-024). Live batch `20261212T101219Z` (`--provider shadow --research live --split development`, approved by the candidate): 28 rows, 0 failed, 4 degraded (extraction: P-005, P-010, P-019, P-029; 6 in `20261211T234602Z`). 26 keep, 1 upgrade (P-026 to Tier 2, R05, needs human approval), 1 review (P-025, R03). R06: P-003, P-005, P-007, P-009, P-010 (potential Tier 1), P-001, P-016, P-019 (potential Tier 2). No recommended tier changed against `20261211T234602Z`. Examined changes: P-007 review to R06 is wrong: `current_roles` counted 2 roles as 4 (the careers page and the Ashby page write the titles differently), and OpenAI `contradictions` went from `none_detected` to `unknown`, which blocks R11. P-011 lost R06: the office article of 2026-12-05 was not found, and the Personio roles do not count in either run. P-020 lost R06: the Ashby board page is empty without JavaScript, and 1 single job page was read (5 before). P-023 R10 to R02: the official page that names "Dalkia Facilities" was not read. Open: these three defects (role wording, Personio, empty board page) are not fixed.
- 2026-12-12: commit `f79eed0` (the batch). ADR-025: seven fixes after an audit of the 28 stored rows (research prompt v1.6, extraction prompt v1.5, rubrics contradictions v1.5 and source_quality v1.7). Replay on the stored batch (no model call): P-007 loses the false R06, P-011 has 13 current roles (0 before), no other decision changes. Codex review: four findings, all fixed; 537 offline tests pass.
- 2026-12-12: commit `8139cb7` (ADR-025). Live run `20261212T110854Z` (P-005, P-007, P-011, P-013, P-020, P-026; `--provider shadow --research live`, approved by the candidate): 6 rows, 0 failed, 0 degraded. P-005: the LinkedIn page is extracted (222 employees; the official 350 stays the largest), R06. P-007: 2 roles, growth `unknown`, `contradictions: none_detected`, R11 review again. P-011: 11 Personio roles, R06 potential Tier 2. P-013: 7 Teamtailor roles, R06 potential Tier 2 (R09 before). P-020: the Ashby board page is empty; 3 of the 4 single job pages failed, the agent found 2 more; exactly 3 roles, R06 potential Tier 1. P-026: upgrade to R02 (entity uncertain), so no R05. The contact page names "Retail Merchant Services Ltd." in this run too, but the model gave no identity item from it, and `home_identity` reads only the home and about pages.
- 2026-12-12: ADR-026: the contact page with the legal name as an identity check. Codex review: two findings, both accepted (privacy, terms and legal pages are out; customer paths do not count). 546 offline tests pass. Check on four stored live runs (no model call): P-026 is confirmed in the two runs where it was uncertain, no other row changes.
- 2026-12-12: commit `eaa2983` (ADR-026). Live run `20261212T112322Z` (P-026, approved by the candidate): the entity is confirmed by code on the contact page (E70), R02 is gone, `contradictions: none_detected`, LinkedIn 176 found. No R05: OpenAI gave `evidence_sufficiency: insufficient`, which fails the headcount gate. The reason text is nearly the same as in the runs with `partial` and an upgrade (`20261211T234602Z`, `20261212T101219Z`). The rubric choices overlap: "no direct, current, scoped evidence for the dimensions that matter" and "some relevant evidence, from one source only" are both true here. Open: a decision on this gate. No change made.
- 2026-12-12: ADR-027 (policy v1.8): the `evidence_sufficiency` label does not block a validated headcount. Codex review: one finding (a rejected booking value could hide an R03 conflict), accepted and fixed. 552 offline tests pass. Old gate against new gate on 267 stored results (no model call): only P-026 in `20261212T112322Z` changes (keep to upgrade, R05). This commit is the frozen version for the holdout batch.
- 2026-12-12: commit `fc175c2` (policy v1.8, the frozen version). **Holdout batch** `20261212T113430Z` (`--provider shadow --research live --split holdout`, approved by the candidate): 15 rows, 0 failed, 0 degraded, 19 minutes, 1,436,983 input and 99,760 output tokens (OpenAI and Jev). The manifests say `-dirty` because the run's own folder is untracked; the code is `fc175c2`. 13 keep, 2 upgrade to Tier 2 (R05, human approval), 0 review. Upgrades: P-002 (entered 47,000 USD, estimate 24; official page "close to 200 people", LinkedIn 197) and P-006 (LinkedIn 210). Potential tier from R06: P-008 and P-015 (Tier 2), P-030 (Tier 1). R02: P-033. The policy v1.8 gate changed no holdout row: both upgrades have `partial`. OpenAI and Jev agree on 46 of 105 labels (contradictions 14 of 15, growth 4, evidence_sufficiency 3).
  - Weak results, not changed and not used to tune: (1) P-006: two copies of one investor release (2026-08-31) say "a team of fewer than 100 people" against LinkedIn 210. The R03 maximum check reads only the official site and the LinkedIn page, OpenAI said `none_detected`, and the decision does not show the conflict. A human must check this upgrade. (2) P-027: LinkedIn shows 428 employees, but the slug `the-kellan-group_2` does not match the company name, so the count is not used (keep, R09). (3) P-030: `travel_intensity: high`, and thus potential Tier 1, rests on one job page with "regular travel between sites". (4) P-002: R05 counts "close to 200" as a minimum of 200; LinkedIn 197 gives the same tier.
  - Disclosure: P-002 had earlier live runs, the reviewer saw all 43 rows before the split, and `labels.yaml` does not exist. Thus this result has no accuracy metric. This is the one holdout run for this version.
- 2026-12-12: `scripts/final_results.py` writes `evaluations/results/final_v1.8.json`: all 43 decisions and the 10 post-signup revisions with policy v1.8, from stored evidence (no model call). 38 keep, 3 upgrade (P-002, P-006, P-026), 2 review (P-007, P-025); 13 sales qualification; 30 provisional. Only P-026 differs from its stored decision. 3,177 of 3,267 evidence items are verified; OpenAI and Jev agree on 122 of 301 labels. The development rows that come from the batch `20261212T101219Z` keep labels of rubric contradictions v1.4.
- 2026-12-12: correction: the ADR-027 comparison on 267 results was not valid for older runs, because their rubric versions made both sides R01. Repeated with the rubric versions of each run: 282 results compared, 2 degraded, only P-026 (`20261212T112322Z`) changes. The conclusion is the same.
- 2026-12-12: the presentation deck (14 slides and 4 appendix slides) is a private Claude slide deck. It replaces the 20-slide outline of MASTER_PLAN §16. Accuracy is shown as not measured.
- 2026-12-12: the deck is revised from the candidate's review brief: 12 main slides and 15 appendix slides. Source: `presentation/deck/`. `python presentation/build.py` writes the Slides project, one HTML page and `presentation/navan-growth-deck.pdf`. The tables come from `final_v1.8.json`. This entry replaces the slide count above.
- 2026-12-12: `scripts/compare_providers.py` writes `evaluations/results/analysis_v1.8.json` (stored evidence and labels, no model call). Labels: 122 the same, 161 with one model unsure, 18 different. If Jev decides: 42 of 43 tier decisions and 28 of 43 follow-ups are the same. What-if for Healf (each confirmed source can set a maximum): only P-006 changes, from upgrade to review. The policy stays v1.8, because P-006 is in the holdout and gave the idea.
- 2026-12-12: Codex fact check of the deck: seven findings, all accepted and fixed (claims that were too strong, the latency comparison, the R12 wording, and a missing guard in the what-if). The results did not change.
- 2026-12-12: the deck is restructured from the final brief: 13 main slides and 18 appendix slides. Healf is in the appendix, and the results slide says that it is disputed. New slides show the development process and three before/after examples (P-011, P-007, P-025). No model call and no policy change. Codex fact check (gpt-6.1-sol, high): four wording findings, all accepted and fixed. Details: `presentation/CHANGELOG.md`. This entry replaces the slide counts above.
- Open: no human labels and no LLM judge run.
- 2026-12-12: the deck is revised from the production and evaluation brief: 15 main slides and 21 appendix slides. New main slides: the AWS topology with official icons, the Step Functions workflow, the golden set and the sales feedback loop. All four show proposed work only (ADR-028). The roadmap slide is joined with the conclusion. No model call, no policy change and no deployment. Checked again: 552 tests pass with the research extra (550 without it), and the replay works in a clean clone. Details: `presentation/CHANGELOG.md`. This entry replaces the slide counts above.
- 2026-12-12: the deck is revised from the clarity and AI architecture brief: 18 main slides and 24 appendix slides. New main slides explain the Strands agent, the structured assessment and the files. `brief.py` now writes a tier change as a proposal and says when travel is unknown; the stored reports are written again from the stored JSON (no decision changed). New: `evaluations/results/final_v1.8.md` and a README for a first-time reader. 553 tests pass. All 42 slides were checked by eye and with an overflow check, and all 26 external links answer. No model call, no rule change and no deployment. **Blocked:** the repository has no public address, so the links to the files are not possible yet. Codex fact check (gpt-6.1-sol, high): no code defect and four wording findings, all accepted and fixed ("110+" is a minimum, pages are cut at 20,000 characters, the limits refuse requests and do not end the agent, and the sequence diagram in `docs/architecture.md` now shows the outbox). This entry replaces the slide counts above.
- 2026-12-12: the deck is revised from the simplification and post-signup brief: 19 main slides and 28 appendix slides. New main slides: the reassessment rules as built, and failure recovery. The slides now link to the public repository (https://github.com/ChuckNomis/navan-growth-intelligence, with its own commit IDs). Found in the code and not changed: P02 needs `evidence_sufficiency: sufficient`, which none of the 43 stored results has, so a verified GBV crossing gives an investigation today; and the annual rate has no minimum period. No model call, no policy change. 553 tests pass, also in a clean clone of the public repository. Codex fact check (gpt-6.1-sol, high): four wording findings, all accepted and fixed. Details: `presentation/CHANGELOG.md`.
- 2026-12-12: the deck is revised from the AI workflow brief: 20 main slides and 30 appendix slides. Four AI slides replace three, the AWS slides show the three AI stages apart, and activity after signup has its own workflow with rules only (ADR-029, design only). No model call, no policy change and no deployment. 553 tests pass. All 50 slides were checked by eye and with an overflow check, and all external links answer. Codex fact check (gpt-6.1-sol, high): six findings, all accepted and fixed (two in `docs/architecture.md`, four in slide wording). Details: `presentation/CHANGELOG.md`. This entry replaces the slide counts above.
- 2026-12-12: the AI section of the deck is simplified from the revision brief: 19 main slides and 31 appendix slides. The extraction slide, the Attio searches and the reasons for each research step are now in the appendix. No model call, no policy change and no deployment. 553 tests pass. All 50 slides were checked by eye and with an overflow check, and all 58 external links answer. Codex fact check (gpt-6.1-sol, high): two findings, both accepted and fixed. Details: `presentation/CHANGELOG.md`. This entry replaces the slide counts above.
