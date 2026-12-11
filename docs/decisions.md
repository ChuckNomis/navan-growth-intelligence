# Architecture decision records

Each ADR has a status, the context, the decision and the consequences.

## ADR-001: Start with Bedrock as the authoritative model provider

- **Status:** Accepted (2026-12-10)
- **Context:** MASTER_PLAN §5 makes Bedrock the default provider and Jev a shadow provider. The candidate considered the OpenAI API in place of Bedrock.
- **Decision:** Keep Bedrock as the plan says. Keep the model provider behind the classifier interface, so that a change to OpenAI stays local to one adapter.
- **Consequences:** Bedrock needs the correct AWS account and model access. If access fails, review this ADR. An OpenAI change also affects Bedrock Guardrails (§11) and must have a replacement for it.

## ADR-002: Keep the routing policy as versioned YAML with stable rule IDs

- **Status:** Accepted (2026-12-10)
- **Context:** MASTER_PLAN §9 asks for versioned policies. §14 has `rubrics/` but no folder for the policy table. The Phase 1 exit asks for a policy table.
- **Decision:** Put the policy in `policies/routing_policy.yaml`, a new top-level folder. Each rule has a stable ID (`R01`–`R10`, `M01`–`M04`, `P01`–`P06`). The YAML holds the thresholds, the parameters and the rule order. The Python policy engine (Phase 3) implements each rule by its ID, and the tests refer to the same IDs. The YAML does not contain an expression language.
- **Consequences:** A reviewer can read the policy without the code. A change to a parameter is a change to the YAML and its version. A change to a rule condition needs a change to the code and its test. Each `RunManifest` records `routing_policy` version.

## ADR-003: Use the same rubric files for Bedrock and Jev

- **Status:** Accepted (2026-12-10)
- **Context:** MASTER_PLAN §8 requires identical questions and labels for both providers. The Jev `TypeSafeDecisionModel` answers choice questions.
- **Decision:** Each file in `rubrics/` has one question and a fixed set of choices with descriptions. Both adapters read the same files. `source_quality.yaml` is applied by the code, not by a classifier.
- **Consequences:** The provider comparison uses the same input. A label change needs a new rubric version, and the old results stay linked to the old version.

## ADR-004: Build the decision engine in stages

- **Status:** Accepted (2026-12-10). Proposed by the Codex review of Phase 1.
- **Context:** In `policies/routing_policy.yaml`, one winning rule set the tier, the follow-up and `provisional` together. The review found three problems from this: R03 hid the upgrade rules, rules cleared `provisional`, and P02 repeated only part of the initial gates.
- **Decision:** Implement `routing/decision_engine.py` (Phase 3) as plain stages:
  1. Resolve evidence: apply `evidence_resolution` (supersession or unresolved conflict) and compute the recomputed baseline.
  2. Choose the tier through one tier gate (`evidence_gates`). `feedback/reassessment.py` uses the same gate for P02.
  3. Choose the follow-up from all matching signals, with an explicit precedence table.
  4. Derive `provisional`, the uncertainties and the reason codes.
- Keep ADR-002: versioned YAML and stable rule IDs. The stages read the rules by ID.
- **Consequences:** The initial decision and the revision cannot use different gates. A follow-up signal cannot hide a tier rule. The follow-up stage needs a precedence table when two signals match, for example R06 and R07.

## ADR-005: Decisions on four open policy questions

- **Status:** Accepted (2026-12-10). The candidate asked the coding agent to decide.
- **Context:** The scenario review (`docs/evaluation.md` §6) found four open questions. The rows that showed them include holdout rows, and the reviewer saw all the data. A threshold chosen to fit those rows would leak the holdout.
- **Rule for these decisions:** use only principles that exist without the data (MASTER_PLAN, logic, cost of an error). Do not choose a number from the rows.
- **Decisions (policy v1.2):**
  1. *Absolute usage.* Add P07: if the prior decision has `NEAR_THRESHOLD` and the activity passes the sample minimum without a decline, give sales qualification with high priority. MASTER_PLAN §9 already gives high priority to "near-threshold opportunity with direct support/travel signals". No new number. A rule on traveler share of headcount was rejected, because no source gives a basis for a share threshold.
  2. *Travelers at or above the employee estimate.* Add revision modifier PM01: reason code `HEADCOUNT_ESTIMATE_STALE` and a research task to refresh the count. Basis: the number of employees who travel cannot exceed the number of employees. Equality also counts, because it is very improbable that every employee travels in the first 30 days. Travelers can include guests, so the effect is research only, never a tier change.
  3. *The 40% growth threshold.* Keep it, marked uncalibrated. It changes only the follow-up, so an error costs sales time, not a tier. A new number chosen now would fit the seen rows. Revisit it with development results only.
  4. *Near band above a threshold.* Add M05: reason code `NEAR_THRESHOLD_ABOVE` when the tier depends on one value within 10% above its threshold. The research verifies that value first. It changes no tier, priority or action. Basis: an estimate error goes in both directions.
- **Consequences:** On the 10 activity rows, P07 applies to P-009 (development) and PM01 to P-018 (holdout). The other rows keep the v1.1 result. Disclose with every result that these rules were written after the reviewer saw the data.

## ADR-006: Step Functions Standard owns the workflow between stages

- **Status:** Accepted (2026-12-10). Phase 2.
- **Context:** The enrichment has fixed stages (ingest, idempotency, baseline, research, classify, route, persist, emit). Each stage needs its own retry, timeout and fallback, and an audit trail. MASTER_PLAN §5 rejects LangGraph and a multi-agent hierarchy.
- **Decision:**
  1. Use Step Functions Standard for the order of the stages, the retries, the Catch fallbacks and the Parallel classifier branches (`docs/architecture.md` §5).
  2. Each Lambda handler is a thin wrapper around a function in `src/navan_growth/`. The local CLI calls the same functions in the same order.
  3. The state holds S3 keys and hashes, not page text.
  4. Standard, not Express: the run takes minutes, and each run needs an execution history for the audit.
- **Consequences:** The workflow logic stays outside the agent, so a model cannot skip a stage. A local run and an AWS run give the same decision for the same frozen bundle. The Phase 4 deploy needs approval from the candidate. Until then, `cdk synth` is the only AWS proof.

## ADR-007: Strands only for the bounded research step

- **Status:** Accepted (2026-12-10). Phase 2.
- **Context:** The research must adapt its queries to gaps and contradictions. All other stages are deterministic or a single structured model call.
- **Decision:**
  1. Use one Strands agent with two tools: Tavily Search and Tavily Extract. The tools are read-only.
  2. The code, not the agent, enforces the caps: 6 searches, 8 extracts, 2 follow-up queries, a token cap and 120 s. A tool call after a cap returns an error to the agent.
  3. The agent returns source IDs and a research summary. It does not return evidence, labels or a tier.
  4. Extraction and classification are separate structured calls, not agent turns.
  5. Verify the Strands SDK API, its pinned version and its Python 3.14 support before Phase 3 code. If it does not support 3.14, use a 3.12 or 3.13 virtual environment.
- **Consequences:** The research trace is small and auditable. An agent error stops at the research stage and gives `research_completeness: failed`, with the baseline as fallback.
- **Verification (2026-12-10):** `strands-agents==1.69.0`, `strands-agents-evals==1.13.2` and `tavily-python==0.8.5` install and import on Python 3.14.0. They are pinned in `pyproject.toml` (extra `research`). The SDK has a per-call `limits` argument (`turns`, `total_tokens`, `output_tokens`, `structured_output_attempts`). The code sets the caps through it.

## ADR-008: Keep model providers behind one classifier interface

- **Status:** Accepted (2026-12-10). Phase 2. It extends ADR-001.
- **Context:** The plan compares Bedrock and Jev on the same evidence. ADR-001 keeps an OpenAI change possible. Model IDs and access change: two Bedrock models gave `AccessDeniedException` on 2026-12-10 (`docs/progress.md`).
- **Decision:**
  1. All providers implement `Classifier.classify(lead, bundle, rubrics) -> ClassificationResult` (`src/navan_growth/classification/interface.py`).
  2. The output contract is the same for all providers: rubric labels from the enums, evidence IDs, optional probabilities and usage. A provider never returns a tier.
  3. Model IDs come from configuration, not from code. Each `ClassificationResult` and `RunManifest` records the model ID.
  4. A provider failure returns a result with a non-ok status. It does not raise. The policy engine then applies R01.
  5. A factory chooses the adapters from `ProviderMode` (`bedrock`, `jev`, `shadow`). In `shadow`, only the Bedrock result reaches the policy engine.
- **Consequences:** A new provider is one adapter and its tests. The contract test checks that the rubric enums agree with the YAML. Provider metadata differs (for example, Jev gives no prompt and no long explanation), so `prompt_version` and `explanation_ref` are optional. The comparison must not pretend that the providers have parity on those fields.

## ADR-009: Classifier adapters on the verified Strands API

- **Status:** Accepted (2026-12-10). Phase 2. From a read of the installed `strands-agents` 1.69.0 source and one live Bedrock call.
- **Context:** MASTER_PLAN §8 proposes `LLMDecisionModel` for Bedrock and `TypeSafeDecisionModel` for Jev. Both return one answer for each question (a choice or `Uncertain`), latency and usage. `LLMDecisionModel` returns no evidence IDs and no probabilities. `TypeSafeDecisionModel` returns probabilities and confidence for each question, reads `TYPESAFE_API_KEY`, uses model `jev-latest` by default, and has a default minimum confidence of 0.5. Both raise exceptions on failure.
- **Decision:**
  1. Bedrock: a Strands `Agent` with `BedrockModel` and `structured_output_model=Assessments`, so that one call returns the labels and the cited evidence IDs (the "documented structured generation" option in §8). A live call on 2026-12-10 returned a valid `Assessments` with Claude Haiku 4.5. Every call sets Strands `limits`.
  2. Jev: `TypeSafeDecisionModel.ask` with one question for each rubric. The question text and the choices come from the same rubric files (ADR-003). Jev gives no evidence IDs, so its `evidence_ids` stay empty. Do not invent them.
  3. `unknown` mapping: for a rubric with an `unknown` choice, the adapter removes `unknown` from the choices and allows `Uncertain`. `Uncertain` maps to `unknown`. For `evidence_sufficiency` (no `unknown`), `Uncertain` maps to `insufficient`, the conservative label, with a warning.
  4. Each adapter catches every exception and returns a `ClassificationResult` with a non-ok status (ADR-008). It does not raise.
  5. `provider_confidence` and `probabilities` come only from Jev metadata. The Bedrock adapter sets them to None: the live call filled `provider_confidence` with verbal confidence, which is not a probability (MASTER_PLAN §7). Phase 3 can remove the two fields from the Bedrock output schema to save tokens.
  6. A strict label-parity check (Bedrock through `LLMDecisionModel`) is an optional extra arm for experiment B, not the default.
- **Consequences:** Bedrock and Jev use the same questions and labels, but the call shapes differ: Bedrock answers all 7 rubrics in one structured call with citations, and Jev answers closed questions. The comparison is at the label level, and the report says so. The Jev choice and question limits (255 choices) are far above our 5 choices.

## ADR-010: Lax type conversion for contracts that a model fills

- **Status:** Accepted (2026-12-10). Phase 2. Found by the live Bedrock test.
- **Context:** Strands builds structured output with `Model(**tool_input)`, which is Python-mode validation. In strict Python mode, Pydantic refuses `"high"` for an enum and `3` for a `Decimal`. Every answer failed, and Strands sent the error back to the model again and again: 81 calls before the run was stopped.
- **Decision:** The contracts that a model fills (`Assessments`, `DimensionAssessment`, `ExtractionResult`, `ExtractedObservation`, `ValueRange`) use `ModelOutputModel`: `extra='forbid'`, frozen, but `strict=False`. All other contracts stay strict.
- **Consequences:** Lax mode only converts types. Unknown fields and labels outside the enums still fail (`test_model_output_contracts_accept_python_mode_from_strands`). The trust checks stay outside the schema: excerpt match, evidence IDs and `result_problems` before routing.

## ADR-011: Engine choices that the policy text does not state

- **Status:** Accepted (2026-12-10). Phase 3. The candidate asked the coding agent to close the open items of the three Phase 3 Codex reviews.
- **Context:** The engine and the revision need some choices that `policies/routing_policy.yaml` v1.2 does not state. Policy changes would need a new policy version and a new evaluation manifest, so these choices are in code and recorded here. None of them uses a number taken from the rows.
- **Decisions:**
  1. *Booking GBV is a separate evidence type.* Only `booking_gbv` (an annual USD booking value) can supersede the entered GBV. `spend` (a budget, a T&E figure or a proxy) never does. MASTER_PLAN §6 says that a budget is not bookings.
  2. *Strict supersession.* A superseding value must be verified, `direct_primary`, `direct` inference, entity scope, one value (not a range), dated, current at the decision time by its rubric window, and its number must be a whole number token in the excerpt (not part of a date, a signed value or a longer number). A type without a day window cannot supersede. A future publication date is unknown freshness. Each condition fails closed: the input stays. `rubrics/source_quality.yaml` v1.1 adds a 365-day window for `booking_gbv`, because an annual figure covers one year.
  3. *Conflicts.* The newest values of one reliability class are compared through the full baseline over both fields. Values that give different tiers are an unresolved conflict (R03). A `direct_primary` value resolves its field, so a disagreement of lower classes about that field, or a recorded conflict whose operands it superseded, is then not a conflict. A value with the same date as a dated estimate does not supersede the estimate; with a different tier it is a conflict. A bundle from after the decision time gives R01.
  4. *Misalignment risk.* R01 gives `unknown`. R03, R04, R05 and R11 give `likely`. R02, R06, R07, R08, or a near-threshold or discrepancy code give `possible`. R09 alone gives `unknown`. Everything else gives `unlikely`. The model's `misalignment_risk` label stays advisory (MASTER_PLAN §8).
  5. *M02 material evidence.* The evidence that the classifier cited and the evidence that the rules used. Freshness is computed again at the decision time from the windows in `rubrics/source_quality.yaml`.
  6. *Cancellations.* `PostSignupEvent.booking_gbv_usd` is net of cancellations and refunds in the window. The product-event adapter must deliver it in this form.
  7. *Support signals.* `PostSignupEvent.support_signals` is kept for audit. No v1.2 rule uses it, and the CSV has none. A rule that uses it needs a new policy version.
  8. *Checkpoints.* The next review is the first of 7, 30, 60 and 90 days after signup that comes after the observation. None after 90 days. The caller gives the signup time. Proposed, from MASTER_PLAN §10.
  10. *Rule order.* The YAML list order sets the precedence at run time. The fallbacks must stay in place: R10 last, P01 first and P06 last. The code checks this when it loads the policy.
  11. *Decision identity.* A decision keeps its `decision_id` through its versions. The pair `decision_id` and `version` identifies a version (`docs/architecture.md` storage table and the revision fixture).
  9. *Approval.* The PoC has no approval store. The revision compares with the prior recommended tier. Add an approval store with the CRM review flow (Phase 4 design).
- **Consequences:** The engine abstains more often than a looser reading would: a value with a number that is not in its excerpt cannot move a tier. Disclose these choices with every result. A later policy version can move items 1 to 5 into the YAML.

## ADR-012: Local PoC only; AWS stays at the design level

- **Status:** Accepted (2026-12-10). The candidate changed the scope after Phase 3.
- **Context:** The assignment needs results on the rows. The Phase 4 AWS build (Step Functions, Lambda, Guardrails, S3, DynamoDB, CDK) adds cost and time, and it does not change the results.
- **Decision:** The system runs only on the local CLI. The AWS architecture stays in `docs/architecture.md` as a design. Phase 4 is not built. The experiment work (`batch`, `evaluate`) comes next. `cdk deploy` is out of scope.
- **Consequences:** The controls that the design gives to AWS are not in the PoC: the guardrail PII filter, the redirect checks, the idempotency and approval stores. Disclose this with the results. The domain library keeps the shape that a Lambda handler can call (ADR-006).

## ADR-013: Headcount ranges, undated headcount, and research by site map

- **Status:** Accepted (2026-12-11). The candidate decided the rules before the first live batch.
- **Context:** The first live runs found headcount mostly as a LinkedIn company size range ("51-200 employees") or as an undated statement on the official site. Policy v1.2 used only a dated, current, official single count, so almost no research value could move a tier. The agent also did not always extract an official page, so the entity stayed uncertain (run `20261210T192312Z`).
- **Decisions:**
  1. *Dates do not matter for headcount.* An undated headcount can be used. `rubrics/source_quality.yaml` v1.2 has no freshness window for headcount, and M02 does not flag headcount. A newer dated value still supersedes an older dated one; an undated value competes with all others, so different tiers give R03. Other evidence types keep their freshness rules.
  2. *Sources for headcount.* An official count or range (`direct_primary`, `direct`) first. If there is none, a LinkedIn company page range. A LinkedIn single number is a member count, not a headcount. Job boards and news do not count.
  3. *Lower bound, never the midpoint.* A range counts by its lower bound, a known minimum, when the whole range is on one side of 150. Lower bound >= 150 gives R05 (upgrade, source cited, human approval, evidence gates). A range wholly below 150 with an estimate >= 150 gives R11 (review, never a downgrade). A range that spans 150 supersedes nothing and gives the new R12 (potential tier one up, medium `sales_qualification`, the tier stays) when its upper bound gives a higher tier. Policy v1.3.
  4. *Corrections.* `rubrics/contradictions.yaml` v1.2: an official headcount (dated or not) or a company page range that differs from the estimate is a correction, not a contradiction. Without this, the classifier marks "24 entered vs 201-500" as material and the evidence gates block R05.
  5. *Site map step.* Before the agent, code calls Tavily Map on the official domain and extracts the home page and the first about, careers, locations and press page (shortest path). The agent then fills the gaps (LinkedIn company page, job boards, news). A URL already retrieved is not extracted again.
  6. *Entity check by code.* If the home page of the supplied domain names the company, code adds a verified `identity` item from that page. A parked or for-sale page, or a page that names no company of that name, gives no item. No model call.
  7. *Budget for each lead.* 10 searches, 14 extracted URLs (up to 5 for the site map step), 240 s for the agent, 300 s for the session, 24 agent turns and 120,000 agent tokens, 80,000 input and 8,000 output extraction tokens.
  8. *Booking GBV words.* A `booking_gbv` value needs a booking word and a USD amount in its excerpt. A budget, an allowance, a per diem or a stipend is refused.
  9. *Evidence summary.* Code writes `evidence_summary.json` and the last report section: for each item, what it found, its source, the classifier labels that cite it, if the decision uses it, and if it alone can change the tier, with the code's reason. No model writes it.
- **Consequences:** More research values can move a tier, and every tier change still needs the evidence gates and human approval. A range can show a possible upgrade without a tier change. The research costs more for each lead (not measured yet). A short company name can match by chance on a home page (shortcut in `home_identity`). The Tavily Map cost and quality are not verified.

## ADR-014: The LinkedIn member count is the headcount found

- **Status:** Accepted (2026-12-11). The candidate decided after the live run `20261211T103957Z`.
- **Context:** In that run, the LinkedIn company page text from Tavily had no "Company size" range. It had only "Employees Now: N", the count of members who list the company. ADR-013 refused it as a member count, so the range rule had no input.
- **Decision:** When the official site gives no headcount, the LinkedIn company page member count is the headcount found. It is a single count, so it goes through R05 (upgrade at 150 or more, evidence gates, human approval) and R11 (review, never a downgrade) like any count. An official value still wins. The excerpt must name employees (a follower count fails); the engine checks this word again on a stored bundle. Policy v1.4, `source_quality` v1.3, `contradictions` v1.3.
- **Consequences:** More rows get a headcount. The member count can be wrong in both directions: former staff and contractors can be in it, and staff without a profile are not. The report cites it as a company page value, not an official count. Disclose this with the results.

## ADR-015: The site map fallback and the fill step

- **Status:** Accepted (2026-12-11). The candidate decided after the live run `20261211T103957Z`.
- **Context:** In that run, the agent used all 10 searches but extracted only 1 to 3 pages. The search results had more official and job pages. For P-009, Tavily Map gave 0 URLs on the official domain, so the site map step extracted only the home page (likely an apex to www redirect, not verified).
- **Decisions:**
  1. *Map fallback.* If the map of `https://<domain>` gives no URL (empty or failed), code maps `https://www.<domain>`. If that also gives none, code makes one search limited to the domain (`include_domains`). It picks the about, careers, locations and press pages from the results as before. This search counts against the 10 searches. A blocked key stops the fallback.
  2. *Fill step.* After the agent (also after an agent error or timeout), code extracts the search results that nobody extracted, up to the remaining extract budget. Official pages first, then one LinkedIn company page (none if one was already tried), then job boards. News and other sites are left out. The trace records a `fill` entry.
  3. *Prompt.* `research.md` v1.3: extract what you find; a snippet is not evidence; the code fills the rest.
  4. *Headcount checks (from the Codex review).* A single headcount needs its number next to a headcount word ("120 employees", "40+ full-time staff", "Employees Now: 117", "headcount of 300"); `validation.count_in_excerpt`, used by extraction and by the engine on a stored bundle. A range can use an em dash or a minus sign and "full-time" before the word. A count from an official careers page (a job posting by its URL) is an official value, so it wins over the LinkedIn count. These changes are in policy v1.4, which no live run used yet.
- **Consequences:** More pages for each lead, so more extraction tokens and Tavily credits. The estimate is 0.25 to 0.27 USD for each row (not measured). A job board page of a company with a similar name can be extracted; the extraction and the entity checks stay the guard. The fill step can wait up to one extract call (30 s) for a tool call of an agent that timed out.
