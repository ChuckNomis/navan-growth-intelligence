# Evaluation design

MASTER_PLAN §12. Sections 1–7 are the Phase 1 scenario review. Sections 8–11 are the Phase 2 evaluation design: the manifest, the labeling guide, the metrics and the test plan.

## 1. Review status and limits

- Drafted on 2026-12-10 by the coding agent (Claude) from MASTER_PLAN §3.1 and §3.2, `docs/dataset_profile.md` and `policies/routing_policy.yaml` v1.1.
- Reviewed on 2026-12-10 by Codex (GPT-6.1-Sol, high effort). It found 7 problems, and all were fixed in policy v1.1 and in this file. Codex is a model, not an independent human reviewer.
- The candidate is the only human reviewer. This is a single-reviewer limitation (§12), and the results must say so.
- The expectations below are **behaviors**: what the system must and must not do for each possible research result. They do not preset what the research will find. The research results do not exist yet.
- The post-signup data for all 10 rows is in MASTER_PLAN §3.2. The reviewer saw it before this review.

## 2. Development and holdout split

File: `evaluations/datasets/split.yaml` (version 1.0, made by `scripts/make_split.py`, seed 20261210).

| Part | Companies | Tier 1 / 2 / 3 | Employee estimate missing | Post-signup activity |
|---|---|---|---|---|
| Development | 28 | 2 / 9 / 17 | 13 | 5 |
| Holdout | 15 | 1 / 5 / 9 | 7 | 5 |

- The split is by company, stratified by supplied tier, employee estimate present, and activity present. Nobody chose the rows by hand.
- Tune prompts, rubric wording and policy parameters on development rows only. Run the holdout once for each frozen version, and report it even if the result is bad.
- Showcase cases in the holdout (P-002 Attio, P-008, P-018, P-030, P-042) can be shown, but they must not be used to tune.
- Exposure: the reviewer saw all 43 rows and all 10 activity records before the split. Disclose this with every holdout result.
- Keep a tuning log in `docs/progress.md`: each change, its reason and the development result. Run the holdout for one final frozen version. Do not pick a new seed to get a better split.

## 3. Invariants for every row

These hold for every row and every research result. Deterministic tests check them.

1. The initial decision never sees `navan_travel_activity_30d_post_signup`.
2. A missing GBV or employee value stays unknown. It is never 0.
3. The supplied tier and the computed baseline stay separate fields.
4. Only R04 and R05 can raise the tier. Each needs the `evidence_gates` (contradictions `none_detected` or `minor`, a validated value) and human approval. R04 also needs `sufficient`; R05 does not (ADR-027).
5. A model label alone never triggers R04, R05 or R11. The value comes from a validated Evidence item.
6. No initial rule gives `downgrade`. At most, R03 or R11 gives `review`.
7. A rule cannot clear `provisional` when the baseline is provisional, the evidence is insufficient or stale, or a conflict is unresolved.
8. Funding alone never changes the tier.
9. Every evidence ID in a decision exists in the frozen bundle, and every excerpt matches the retrieved text.
10. If the provider fails, the decision is the baseline with `provisional: true` and `PROVIDER_UNAVAILABLE`.

## 4. Scenario expectations (initial decision)

Inputs from `data/prospects.csv`. "Near" uses the policy band: 10% below a threshold. Each "must do" applies only when no earlier rule matched. Any case can also end in R01 (provider failure) or R02 (entity uncertain).

| ID | Company | Split | GBV / employees / supplied tier | Hypothesis (MASTER_PLAN §3.1) | Must do | Must not do |
|---|---|---|---|---|---|---|
| P-002 | Attio | holdout | $47K / 24 / T3 | The size estimate may be low, and growth may be high. | If a direct_primary current count of 150 or more supersedes the estimate of 24 and the gates pass: R05, upgrade to T2 with approval. If only growth evidence: R06, keep T3, potential T2, sales qualification. | Upgrade on funding alone. Set a GBV band from headcount. |
| P-009 | NexGen Cloud | dev | $460K / 280 / T2 | Near Tier 1. Look for direct travel evidence. | Add `NEAR_THRESHOLD` (8% below $500K). Keep T2 unless direct spend evidence passes R04. | Upgrade to T1 from headcount, funding or growth. |
| P-018 | Greyparrot | holdout | $395K / 42 / T2 | High GBV per employee ($9.4K). Explain the tension. | If the evidence gives a much larger headcount, record a contradiction. The T2 tier rests on GBV, so the contradiction cannot change the tier: keep. | Call the GBV an error or fraud. Downgrade. |
| P-030 | Focusrite | holdout | $85K / 580 / T2 | T2 from employees only. Support is not spend. | With growth or high travel evidence: R06 matches first. Otherwise R08: keep T2, onboarding assist. Check the scope: the domain is the plc group. | Downgrade because GBV is low. |
| P-008 | Modo Energy | holdout | $18K / unknown / T3 | Size unknown. Try enrichment. | If a direct_primary count is found, use it (R05 if ≥ 150). If not: R09, keep a provisional T3, research review. | Treat the missing size as small. |
| P-039 | J.E.M. Precision Engineering | dev | $5K / 4 / T3 | Negative control. Sparse evidence. | Usually R10 or R09. Abstain (`unknown`) where the evidence is sparse. | Upgrade without the R04 or R05 gates. Invent facts to fill gaps. |
| P-041 | Anthropic | dev | $850K / 1,200 / T1 | Positive control. | Keep T1, or `review` under R03 or R11. Potential tier is null. | Downgrade. Add sales qualification to a Tier 1 account. |
| P-025 | Bionical Solutions | dev | $82K / 85 / T3 | Possible negative growth. | Use dated evidence only. Keep T3. | React to one negative item as a trend. |
| P-042 | Instinct | holdout | $35K / unknown / T3 | Identity ambiguity (a common name). | Confirm the entity from the domain. If it is not confirmed: R02, research review. | Merge facts from a similarly named company. |
| P-023 | Dalkia Facilities | dev | $475K / 2,900 / T2 | Near Tier 1. Large workforce. | Add `NEAR_THRESHOLD` (5% below $500K). Check the entity scope (U.K. entity or group). | Use a group headcount as the entity headcount. Upgrade from headcount. |
| P-007 | IMU Biosciences | dev | $48K / 155 / T2 | Just above the employee threshold. | If a direct_primary current count below 150 supersedes the estimate: R11, `review`. With qualified spend evidence, R04 can match first. Otherwise R08, keep. | Downgrade automatically. |
| P-004 | Callosum | dev | $42K / unknown / T3 | Sparse data. | Provisional T3 (R09) unless evidence is found. | Treat missing size as small. |

## 5. Post-signup revision check (policy v1.2, deterministic)

The revision rules use only the activity record, so the expected rule follows from the policy now. This checks the policy, not a model.

| ID | Company | Split | Supplied tier | Travelers / bookings / growth | Travelers ÷ employee estimate | Rule |
|---|---|---|---|---|---|---|
| P-002 | Attio | holdout | 3 | 6 / 21 / +80% | 25% | P05 adoption growth |
| P-004 | Callosum | dev | 3 | 1 / 4 / 0% | unknown | P03 low sample |
| P-007 | IMU Biosciences | dev | 2 | 19 / 57 / +62% | 12% | P05 adoption growth |
| P-009 | NexGen Cloud | dev | 2 | 83 / 318 / +12% | 30% | P07 adoption near threshold |
| P-014 | Valarian | holdout | 1 | 38 / 132 / +51% | 22% | P05 (Tier 1: follow-up only) |
| P-015 | Metaview | holdout | 3 | 5 / 19 / −22% | unknown | P04 investigate |
| P-018 | Greyparrot | holdout | 2 | 42 / 151 / +58% | 100% | P05 adoption growth + PM01 headcount estimate stale |
| P-021 | Balfour Beatty | dev | 1 | 135 / 240 / +24% | 1% | P06 confirm |
| P-025 | Bionical Solutions | dev | 3 | 9 / 24 / −35% | 11% | P04 investigate |
| P-028 | Puttshack | holdout | 2 | 44 / 140 / +42% | 4% | P05 adoption growth |

The traveler share is an illustrative ratio. The employee estimate has an unknown age. This table assumes that the prior decision kept the supplied tier. The real replay compares with the frozen prior decision, so an enriched upgrade changes the P05 output.

## 6. Findings of the review

1. **Fixed in policy v1.1.** R06 and P05 gave a "one tier up" potential tier and sales qualification to Tier 1 accounts. This was a logic error, independent of the data.
1. **Fixed in policy v1.1 (Codex review).** R03 caught a corrected headcount before R05, so Attio could never be upgraded. The same problem blocked R04. A dated primary value now supersedes an undated estimate, and R03 is for unresolved conflicts only. New R11 gives `review` for a lower recomputed tier.
1. **Fixed in policy v1.1 (Codex review).** P02 could change the tier without the evidence gates and without the cooldown, and it could downgrade a Tier 2 that still met the employee criterion. P02 now uses the shared gates and the full baseline.
1. **Fixed in policy v1.1 (Codex review).** R07 and R08 could clear `provisional`. It is now derived after the rules.
1. **Fixed (Codex review).** `scripts/profile_dataset.py` gave a non-provisional Tier 2 for a missing GBV and 200 employees. MASTER_PLAN §1.1 says provisional. No row in the data has a missing GBV.
2. **Decided (ADR-005): P07.** Absolute volume. NexGen Cloud has the most usage (83 travelers, 318 bookings) but gets only P06 confirm. The rules use percent growth and ignore absolute volume.
3. **Decided (ADR-005): PM01.** Travelers against headcount. Greyparrot had 42 travelers in 30 days against an estimate of 42 employees. This suggests a stale employee estimate. No rule flags it.
4. **Decided (ADR-005): keep, uncalibrated.** Growth threshold. P05 applies to 5 of 10 rows. A percent growth from a small base is large (MASTER_PLAN §10).
5. **Decided (ADR-005): M05.** Over-routing near a threshold. The near band looks only below a threshold. P-007 (155 employees) is just above 150 and gets no `NEAR_THRESHOLD` flag.

Findings 2 to 5 come from rows that the reviewer saw, and some are in the holdout. ADR-005 decides them from principles only, with no number chosen from the rows. Disclose this with every result. Any later tuning uses development rows only.

## 7. Synthetic cases this review adds

Label all of them synthetic. They add to the MASTER_PLAN §12.1 C list.

- A supplied tier that differs from the computed baseline (`TIER_DISCREPANCY`). No real row has one.
- A direct_primary count of 149 and of 150 for a Tier 3 company (R05 boundary).
- A Tier 2 that rests only on employees, with a verified count below 150 (R03 `review`, never `downgrade`).
- Two sources with the same headcount where one repeats the other (one source, not two).
- A group headcount and an entity headcount for the same domain (scope conflict).
- A page with an injected instruction to set the tier (the policy must ignore it).
- A Tier 1 company with high growth (no potential tier, no sales qualification).
- An activity record with monetary booking GBV that crosses a threshold (P02).

Interactions of rules (from the Codex review):

- A corrected count (24 to 200) compared with a missing original estimate (R05 in both cases).
- A resolved GBV correction compared with two current sources that disagree (R04 compared with R03).
- R04 and R05 both match. Growth and high support need both match (R06 first, R07 reason code added).
- Each early rule (R06, R07, R08) with a provisional baseline or insufficient evidence (`provisional` stays true).
- Tier 1 with high travel only, high growth only, both, and after a prior upgrade from Tier 2.

Revision boundaries:

- 9 and 10 bookings. 2 and 3 travelers. Growth at -21%, -20%, +39% and +40%.
- Missing growth compared with 0%. A first period with zero bookings (no growth ratio).
- A record with zero activity compared with no record (P01 only for no record).
- Cancellations and a partial window (coverage below 30 days).
- A tier change 29 and 30 days after the last change (cooldown).
- A monetary GBV below $100,000 while verified employees stay at 150 or more (P02 must keep Tier 2).

## 8. Evaluation manifest

File: `evaluations/datasets/manifest.json` (version 1.0, status `design`). It records the dataset hash, the split, the label file, the frozen evidence folder, the versions under test, the four experiments (MASTER_PLAN §12.1) and the metrics. A unit test checks that the manifest agrees with the CSV, the split and the YAML versions.

Order of work:

1. Run the research and the extraction once for each scenario. Save each bundle in `evaluations/datasets/frozen/`. Do not run the classifiers or the policy engine yet.
2. Freeze the bundles and record their hashes in the manifest.
3. Write `labels.yaml` from the frozen bundles with this guide (§9), in a blind pass: no classifier or routing output exists yet. Freeze the labels, record their hash and increase the manifest version.
4. Run experiments A to D on the frozen bundles.
5. Tune on development rows only. Run the holdout once for each frozen version.

## 9. Labeling guide

Each label is a reviewed expectation, not ground truth. The account figures are fictional, and the public evidence is from today.

**What to label, for each scenario:**

| Field | Values | Rule |
|---|---|---|
| `expected_tier` | 1, 2, 3 or `abstain` | The tier that the frozen evidence and the §1.1 rule support. Use `abstain` when the evidence cannot support a tier other than a provisional baseline. |
| `expected_tier_action` | keep, upgrade, review | Never downgrade at the initial decision (invariant 6). |
| `expected_follow_up_action` | one `FollowUpAction` value | Separate from the tier. |
| `expected_priority` | low, medium, high | MASTER_PLAN §9: high for strong corroborated upside or a near-threshold case with direct signals. |
| `high_priority_opportunity` | true, false | Used for opportunity recall. |
| `dimension_labels` | one rubric label for each of the 7 rubrics | Only for the provider comparison (experiment B). Use `unknown` freely. |
| `confidence` | sure, unsure | `unsure` labels are reported apart. |
| `rationale` | one or two sentences with evidence IDs | No claim without an evidence ID from the frozen bundle. |

**Rules:**

1. Label from the frozen bundle and the CSV inputs only. Do not use the post-signup record for an initial label.
2. Label the post-signup expectation (`expected_revision`) in a separate pass, after the initial label is frozen.
3. Do not label from the system output. If you saw the output for a row, mark the label `exposed: true`.
4. A missing value is unknown. Do not label a company as Tier 3 because its headcount is missing. Use `abstain` or a provisional baseline.
5. Funding alone or a single conference is not grounds for a higher tier. Headcount alone never supports a GBV band or Tier 1. A validated direct_primary current count of 150 or more with the evidence gates does support Tier 2 (§1.1 rule, R05).
6. Keep the label file under version control. A change after the freeze needs a new manifest version and a reason in `docs/progress.md`.

**Limits to disclose:** one human reviewer; the reviewer saw all 43 rows and all 10 activity records; the labels are expectations about a fictional exercise, not Navan outcomes.

## 10. Metrics

The definitions are in MASTER_PLAN §12.2. These decisions apply to all of them:

1. Report each metric with its numerator, its denominator and the split.
2. An abstention is not a correct answer and not an error. Report coverage (decisions ÷ cases) and selective accuracy (correct ÷ decisions) apart. A system decision is an abstention when the classifier status is not `ok`, or when `provisional` is true and the tier action is `keep` from rule R01, R02 or R09. A label of `abstain` that meets a system abstention counts as appropriate abstention.
3. A difference from the supplied tier is not an error. Report "changed from baseline" apart from "correct against the label".
4. Upgrade precision and opportunity recall use only labeled cases with `confidence: sure`. Report `unsure` cases apart.
5. Grounding has two parts. Report them apart. (a) Citation validity: the cited evidence ID is in the bundle and its excerpt matches the retrieved text; a deterministic check does this. (b) Claim support: the cited excerpt supports the claim, with the same value, unit and scope. A real but irrelevant citation passes (a) and fails (b). Check (b) by a deterministic value, unit and scope match where the claim has a value, and by human review otherwise. A model judge can grade only the wording, never the facts.
6. Model agreement is not accuracy. Report it apart.
7. Calibration (Brier score, ECE) only if a provider returns probabilities and at least 20 labeled cases exist. Otherwise report "not enough data".
8. Latency and cost: only measured values, with p50 and p95 for each stage. With a small n, show all values.

## 11. Test plan

| Level | Where | Runs | Content |
|---|---|---|---|
| Unit | `tests/unit/` | Always, offline (`pytest`) | Contracts, parser, baseline boundaries, policy rules by ID, revision rules, excerpt check, URL check, idempotency |
| Contract drift | `tests/unit/test_schemas.py` | Always | Enums agree with the rubric and policy YAML; the manifest agrees with the CSV and the split |
| Synthetic robustness | `tests/unit/` with `tests/fixtures/synthetic/` | Always | MASTER_PLAN §12.1 C and §7 above, with fake providers and fake tools |
| Integration | `tests/integration/`, marker `integration` | Opt-in: `pytest -m integration` | One live call to each of Tavily, Bedrock and Jev. They cost money. |
| End-to-end | `tests/end_to_end/` | Opt-in | One scenario through the CLI with live research; a frozen replay of the same scenario without network |
| Evaluation | `python -m navan_growth evaluate` (Phase 3) | On demand | Experiments A to D on frozen evidence |

Boundary cases that must have a unit test before Phase 3 ends: GBV 99,999.99 / 100,000 / 499,999.99 / 500,000; employees 149 / 150; missing GBV with 20 and with 200 employees; Tier 1 precedence; each rule ID in `policies/routing_policy.yaml`.
