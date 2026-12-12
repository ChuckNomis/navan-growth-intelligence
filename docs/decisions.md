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
  5. *After the live run `20261211T111653Z` (candidate decision).* The extraction budget is 100,000 input and 24,000 output tokens, so that all 14 pages are read (8,000 output tokens stopped after 5 to 7 pages; a page used 1,200 to 1,900 output tokens). The fill step skips page copies (www and apex, a query, an end slash), skips files such as `.txt`, and takes about, careers, locations and press pages first. A single headcount of 0 is not a headcount, also in the conflict scan. A page copy keeps its path case, and a search date reaches a seeded page through a copy.
- **Consequences:** More pages for each lead, so more extraction tokens and Tavily credits. The estimate is 0.25 to 0.27 USD for each row (not measured). A job board page of a company with a similar name can be extracted; the extraction and the entity checks stay the guard. The fill step can wait up to one extract call (30 s) for a tool call of an agent that timed out.

## ADR-016: OpenAI as the model provider, Bedrock kept

- **Status:** Accepted (2026-12-11). The candidate decided after the live run `20261211T113104Z`.
- **Context:** The PoC needs a model for three Strands agents: the research agent, the evidence extraction and the classifier. All three used Bedrock. The candidate wants the OpenAI API for the PoC.
- **Decisions:**
  1. `MODEL_PROVIDER` in `.env` (`openai` or `bedrock`, default `openai`) selects the model of research, extraction and the authoritative classifier in `shadow` mode. One model ID: `OPENAI_MODEL_ID` or `BEDROCK_MODEL_ID`. `OPENAI_API_KEY` stays in `.env`.
  2. Both providers stay. New provider mode `openai`; `bedrock` stays. `shadow` means: the `MODEL_PROVIDER` classifier is authoritative, and Jev is recorded only.
  3. One shared model factory (`navan_growth/llm.py`). The classifier is `classification/model.py` (`ModelClassifier`, was `BedrockClassifier`). The rubrics, prompts, validation, policy and the Jev shadow do not change.
  4. The manifest records the provider: `config.model_provider`, `model.research` and `model.extraction` as `provider:model_id`, and the classifier result names its provider. Old runs that say `bedrock` still load for replay and report.
- **Consequences:** A run with `MODEL_PROVIDER=openai` needs no AWS credentials. Company-level public text and fictional account figures go to OpenAI. Results from OpenAI and from Bedrock are not the same model: do not compare them as one series. The OpenAI call uses `temperature` 0 and `max_completion_tokens`; a model that refuses `temperature` 0 gives a provider error on the first call.

## ADR-017: Facts about the correct company, and a classifier that reasons

- **Status:** Accepted (2026-12-11). The candidate asked for the fixes after the runs `20261211T120101Z` and `20261211T120250Z`.
- **Context:** Three problems in the live runs. (1) In P-001, the classifier cited pages about other companies: job boards of "Gradient AI" (`greenhouse.io/gradientai`, `roletrackr.com`), which never name Gradient Labs, and a LinkedIn page of a same-name design studio in Pittsburgh. The model set the scope `entity` for all of them. (2) In P-007, extraction typed UK Biobank sample counts as `travel`. (3) gpt-6-luna accepts tools on Chat Completions only with reasoning off.
- **Decision:**
  1. Code check in `research/extraction.py`: an off-domain page that does not name the company gets the scope `unknown` for each item, with a warning. The decision engine already uses only `entity` items for a tier input.
  2. Extraction prompt v1.2: an off-domain page gets the first 600 characters of the official home page. The model sets the scope `unknown` when the page describes a different business, product or location. The prompt defines `travel` as business travel by the company's own staff.
  3. The OpenAI classifier uses the Responses API with reasoning effort `low` (`llm.py`, `classification/model.py`), with 8,000 more output tokens for reasoning and a 60 s deadline. Research and extraction stay on Chat Completions with reasoning off, because their token budgets assume no reasoning.
  4. The sales summary (`brief.py`) shows only `entity` items.
  5. The research agent gets 4,000 output tokens for each call: 2,000 cut a long tool call in run `20261211T122603Z` (P-010).
- **Consequences:** A same-name page that names the company still passes the code check. Only the model's comparison with the official site can catch it. That is a model judgment, so it can fail. Classifier results with reasoning and without reasoning are not the same series. Compare them only within one setting.

## ADR-018: The largest known headcount wins, and the LinkedIn page by its slug

- **Status:** Accepted (2026-12-11). The candidate decided after the live batch `20261211T130534Z` (28 development rows).
- **Context:** In that batch, all 28 rows kept their tier. Four problems:
  1. The LinkedIn "Employees Now" counts did not count. The Tavily text of a LinkedIn page has no website link, so the model set the scope `unknown` (P-025 Bionical 172, P-026 Retail Merchant Services 176, P-020 HIVED 201). The engine uses only `entity` items, and since ADR-017 the classifiers do not see `unknown` items.
  2. An official value hid all LinkedIn values. In P-020 the careers page "We hit 50 employees" (a 2023 milestone) won over the LinkedIn count 201 and the official "120+ people". The candidate wants the system to use the newer, larger information.
  3. The extraction model gave no value for "The HIVED team has recently grown to 120+ people".
  4. In P-019 one research-agent message had about 206 parallel `web_search` calls and hit the 4,000-token limit (`MaxTokensReachedException`). The batch summary counted the row as `ok`, because only the decision status was counted.
- **Decisions:**
  1. *LinkedIn page by its slug.* `research.tools.linked_company_page`: a LinkedIn `/company/<slug>` page is the lead's page when the slug, without a legal suffix (ltd, limited, inc, llc, plc, gmbh, uk, hq), is the domain, the first domain label or the company name (letters and digits only). Extraction then sets the scope `unknown` to `entity` for its items, with a warning. The engine applies the same rule to stored bundles.
  2. *The largest known minimum wins.* Each official or LinkedIn company-page headcount (count or range lower bound) is a known minimum. The largest one supersedes the estimate. An official value no longer wins by its class. Different headcounts are not an R03 conflict. A range that spans 150 gives R12 only while no value reaches 150. A value dated on or before a dated estimate still does not supersede it. Policy v1.5.
  3. *A count from the excerpt.* A verified headcount item without a value gets the one count written in its excerpt next to a headcount word (`validation.excerpt_count`). Two different counts, or none, give no value.
  4. *One tool call at a time.* The research agent model (OpenAI) has `parallel_tool_calls: false`. Bedrock has no such switch here (shortcut).
  5. *Batch summary.* Each row records `degraded_stages` from its manifest. A row with a degraded or failed stage counts as degraded.
  6. *After the Codex review.* One scope rule for all stages: `research.tools.effective_scope` is used by the engine, the classifier input (the item shows scope `entity`) and the citation check; the stored item keeps its original scope. `excerpt_count` refuses a decimal, a date and a range end. A recorded conflict between eligible headcounts is resolved by the largest value. The slug check uses the exact company-page path of `check_url`, and a legal suffix can end with a dot. Rubric `contradictions` v1.4: two headcounts of this company that differ are not a contradiction.
  7. *Gate for a headcount (candidate decision).* R05, and R11 from a headcount, pass the sufficiency gate with `partial` or `sufficient` (`evidence_gates.headcount_evidence_sufficiency`). A booking value (R04) still needs `sufficient`. The contradictions gate and human approval stay. A value that fails its gate supersedes nothing in the recomputed tier.
- **Consequences:** More rows get a research headcount, mostly from LinkedIn. The LinkedIn member count can be too high (former staff) or too low (staff without a profile), and the largest value can be an old peak. A same-name company with the same slug passes the slug check. Every tier change still needs the evidence gates and human approval. Offline preview on the stored batch (stored OpenAI labels, illustrative, not a new run): P-026 becomes an upgrade to Tier 2 (R05, LinkedIn 176, human approval); P-007 gets R11 review (LinkedIn 79 below the estimate 155; never a downgrade); P-025 stays blocked by `contradictions: material`.

## ADR-019: A live job page is current hiring evidence, publication dates, and the job board step

- **Status:** Accepted (2026-12-11). The candidate asked for this fix after the frozen batch `20261211T143950Z`.
- **Context:** In the live batch `20261211T130534Z`, 0 of 1,812 verified items had a publication date. All items had freshness `unknown`. Rubric `growth` v1.0 says "Use only dated evidence", so OpenAI gave growth `unknown` in 26 of 28 rows. The research found 110 hiring items. 70 of them were entity items from job pages (careers pages and job boards).
- **Decisions:**
  1. *Observed open.* A hiring item from a job page is current hiring evidence on the date that the code retrieved the page (`research.tools.observed_open`). This date is not a publication date. `published_at` and the freshness label stay unknown, and the schema keeps its rule "an unknown publication date cannot be current".
  2. *Fail closed.* No observed date for: an item with a publication date (the normal window applies), a press or news host or path (a "jobs" story is not a job page), an excerpt with "closed", "expired", "no longer", "filled" or "archived", a type other than hiring, and a URL that is not a job page (`source_type`).
  3. *Derived, not stored.* The classifier input adds `observed_open_on` to the item (`classification/interface._shown`), as ADR-018 does for the scope. The stored item and the bundle digest do not change, so frozen bundles of older runs get the rule. The report shows "observed open on <date>" in the freshness column.
  4. *Rubrics.* `growth` v1.1: an item with `observed_open_on` is current hiring evidence; one open role alone does not show growth (it can replace a person who left). `source_quality` v1.4 records the rule for the code. `evidence_sufficiency` does not change.
  5. *Tavily dates.* The Tavily search API returns `published_date` only when `include_published_date` is true; only the `news` topic sets it by default (docs.tavily.com, search endpoint, read 2026-12-11). Our searches use the default topic `general` without the flag. Now every search sends `include_published_date=True`. No news-topic search is added. Tavily calls the date its "best estimate of when the source was published or last updated", so a change date can show as a publication date.
  6. *A page date from the page text* (`research.tools.page_date`). Only when Tavily gives no date. A label at the start of a line in the first 2,000 characters, then the date: "Published", "Posted", "Date posted", "Posted on", "For immediate release". Formats: `2026-03-03`, `3 March 2026`, `March 3, 2026`. Fail closed: two different dates, an invalid date, a date after the retrieval date, a date in a sentence, a numeric d/m date and "Last updated" give no date. On the 323 stored pages of `20261211T130534Z`, 3 pages get a date; a bare date line is not used, because the pages show lists, filing tables and effective dates.
  7. *Job board step* (`ResearchSession.jobs`, before the agent). One search limited to Greenhouse, Lever, Ashby and Workable ("<company> jobs"), then the board root of each result whose first path segment is the domain or the company name (`job_board`, the ADR-018 slug key), at most 2. It uses the existing budgets: 1 of the 10 searches and up to 2 of the 14 extracts. Research prompt v1.4 lists these pages for the agent. Extraction prompt v1.3: each distinct open role is a hiring item with its title and place in the excerpt, and each country with an open role is a footprint item.
  8. *After the Codex review* (gpt-6.1-sol, high; five findings, all accepted). `observed_open` now needs the lead domain and company name and a verified item. A job page is an official careers page (a `careers` or `jobs` host, or a whole path segment such as `careers` or `jobs` on the domain) or this company's board (`job_board`). A story segment (press, news, blog, media, stories, insights), an aggregator and a spoofed board host fail closed. The board slug is the raw first path segment, letters, digits, `-` and `_` only, so an encoded delimiter cannot change the tenant. `page_date` reads the raw page before the phone redaction (which masked ISO dates); only the date is kept. The job board step runs before the blocked-session guard, so a quota error starts no research model. Month names are whole words, and a date cannot continue (`2026-03-03-99`).
- **Consequences:** On the stored bundles of `20261211T130534Z`, 54 usable hiring items in 16 rows get an observed date (69 in 18 rows before the review). Some real boards now fail closed: an Ashby slug that is not the company key (P-016 `axle-careers`), Teamtailor (not in the board list) and aggregators such as landed.jobs. A job board can show a role that is filled but not yet removed. The words check reads only the excerpt, not the full page (shortcut). The growth label still comes from the classifier, and R06 gives a sales follow-up only, never a tier change. Fixes 5 to 7 act only in a new live run; frozen runs keep their stored dates and pages. A same-name company with the same board slug passes the slug check. An Ashby or Workable board can give little text (the page is built by script). Whether Tavily `include_domains` matches the board subdomains is not verified live.

## ADR-020: A cap on job page extraction, open roles as growth hiring, and Tavily dates in the trace

- **Status:** Accepted (2026-12-11). The candidate decided after the live batch `20261211T155824Z` (28 development rows).
- **Context:** Three problems in that batch:
  1. Extraction prompt v1.3 asks for one hiring item for each open role. A job board can have 30 or more roles. The output went over the 2,000-token limit in 13 pages (1 before), 11 of them job pages (`MaxTokensReachedException`, `limit_turns`). P-026 lost its LinkedIn headcount; P-041 lost most roles.
  2. Growth stayed `unknown` in 26 of 28 rows. OpenAI wrote that current open roles "do not establish growth hiring". Rubric `growth` v1.1 did not say when open roles are growth hiring.
  3. Only 20 of 1,944 verified items had a date. The trace did not keep the Tavily date of each search result, so the cause is not known.
- **Decisions:**
  1. *Extraction cap.* Prompt `evidence_extraction` v1.4: at most 12 roles a page, for the excerpt the shortest passage with the role title and its location, at most 6 country footprint items, and the total in `missing_information` (kept in `extraction.json`). The extraction output limit is 3,000 tokens (`extraction.MAX_OUTPUT_TOKENS`); the classifier keeps 2,000.
  2. *Open roles as growth hiring (candidate decision).* Rubric `growth` v1.2: 3 or more distinct current roles, or 2 or more distinct current roles in 2 or more countries, are growth hiring, one current scoped source of expansion. One role alone still does not show growth. The policy engine does not change. The rule is proposed, not Navan policy: calibrate it on the development split.
  3. *Tavily dates in the trace.* Each `search` trace entry has `published_dates`, the raw Tavily value of each kept result, in the order of `urls`. No new call and no cost.
  4. *Tavily date form (bug found by item 3, batch `20261211T200626Z`).* Tavily search sends `published_date` in RFC 2822 form (`Thu, 09 Jul 2026 00:00:00 GMT`). `research.tools._date` read only ISO dates, so 116 of 339 extracted pages lost their date. `_date` now also reads RFC 2822 (`email.utils.parsedate_to_datetime`); an invalid date stays unknown.
  5. *Current roles counted by code (after run `20261211T211119Z`).* With dates, OpenAI gave growth `unknown` for P-003: five current roles in the bundle (three with scope entity, in Boston and London), but the model wrote "only two have published dates within 90 days". `classification.interface.current_roles` counts the distinct current roles (verified, scope entity, freshness `current` or observed open; the first excerpt line is the role key) and the classifier input gets `current_hiring` (`distinct_current_roles`, one evidence ID each). Rubric `growth` v1.3 tells the model to use this number. The country branch stays a model judgment. The count can be too high when one role has two wordings (P-010). The model still sets the label; no code check rejects it.
  6. *After the Codex review of item 5* (gpt-6.1-sol, high; three findings, all accepted). A role counts only from a job page (`research.tools.job_page`), never with a closed, expired or filled excerpt (also when it has a date), and only when its first line looks like a title (at most 80 characters, no sentence end). A blank first line adds no role. On the stored bundles of `20261211T211119Z`: P-003 3, P-005 0, P-007 2, P-010 10, P-041 1.
  7. *Code check of the growth label (candidate decision, after frozen run `20261211T221702Z`).* OpenAI gave P-007 `growing` on two roles only (E12, E13, no location), and its own note said two roles do not meet the rule. `classification.interface.growth_problem`: a `growing` or `rapidly_growing` label that cites only hiring items (or no item) needs 3 or more distinct current roles (`current_roles`). Else the model adapter sets this one label to `unknown` and records a warning; the other labels stay. A `result_problems` entry would discard the whole result (R01, no retry), so it is not used. Rubric `growth` v1.4: the two-country branch must also cite the footprint item of each country, so it is not checked here. Jev gives no evidence IDs, so its label is not checked, in `shadow` and also in the `jev` experiment mode (there Jev is authoritative and an unchecked `growing` can reach R06). Codex review (gpt-6.1-sol, high): this one documentation finding. After the stability test (run `20261211T223318Z`: P-007 `growing` on two roles and E68, an undated growth item), a cited non-hiring item passes the check only when its freshness is `current`. Codex review (gpt-6.1-sol, high), one finding, accepted: `source_quality` had no window for `growth`, so a growth item was never `current`, even one published today. `source_quality` v1.5 adds `growth: 180` (the 6 to 12 month horizon). Stored bundles keep their freshness; only new extraction uses the window. Known limits: one current cited non-hiring item passes the check (the two-country branch is a model judgment), and `rapidly_growing` on 3 roles from one source stays a model judgment.
  8. *A maximum headcount below 150 is a conflict by code (candidate decision, policy v1.6, after live run `20261211T224146Z`).* P-025 got an upgrade to Tier 2 (R05, LinkedIn 172) because OpenAI called the contradictions `minor`; on the same three headcounts (172, "employs fewer than 100 employees" in the 2026 statement, "over 700") it said `material` in `20261211T200626Z`. `validation.excerpt_upper_bound` reads a maximum ("fewer than", "less than", "under", "below" N gives N-1; "up to", "no more than" N gives N). In `resolve`, when the winning count is 150 or more and a verified headcount item of the company from a headcount source sets a maximum below 150, both IDs are an R03 conflict that changes the tier (review). The rule can only block an upgrade. ADR-018 does not change. Also fixed: `excerpt_count` and `_headcounts` read "fewer than 200 employees" as a count of 200, a known minimum; a maximum is now never a count. Not covered: an estimate of 150 or more against a maximum below 150 (a downward case, R11), and other wordings ("a team of under 100" passes).
  9. *After the Codex review of item 8* (gpt-6.1-sol, high; four findings, all accepted). "No fewer than" and "not less than" are minimums, not maximums. Whitespace (a line break) inside a phrase still matches. The conflict is added only when the two values give different tiers (a GBV that sets Tier 1 or Tier 2 alone makes the headcount irrelevant). Only the number of the maximum phrase is excluded from the counts; an item that also states 150 or more ("grew from fewer than 100 employees to over 700 staff") is not a maximum now. Known limit: the code does not read if a maximum is past or present.
- **Consequences:** More rows can get `growing` and then R06 (a potential tier and qualification, not a tier change). The tier still needs the policy rules and human approval. The cap loses the roles after the twelfth; the total stays in the extraction output. Old runs are not rewritten.

## ADR-021: Why each rule matched, with its labels and its sources, in the sales summary

- **Status:** Accepted (2026-12-12). The candidate asked for it after the live run `20261211T230543Z`: the sales person must see why each rule or policy matched, from which source and which evidence, with as much information as possible.
- **Context:** The report had a sales summary, a classifier label table, the evidence table and the evidence summary (ADR-013). The decision kept one merged list, `supporting_evidence_ids`, so the link between a rule and the items it used was lost.
- **Decisions:**
  1. `RoutingDecision.rule_evidence` (default empty): for each matched rule, the verified evidence IDs it used; `M02_STALE_EVIDENCE` lists the stale items (`decision_engine._stale` now returns them). The field is information only; no rule reads it.
  2. `brief.why`: for each matched rule in policy order, what it means in plain words, whether it set the decision, the labels it read (the authoritative provider's label, its cited IDs and the model's own note) and each item it used: what the source says, the literal excerpt, the value, how far the source can be trusted, the URL, the publication and retrieval dates, the freshness (with "observed open on", ADR-019) and the code's tier effect (`evidence_summary.json`). R06 shows only the label that matched (growth growing, or travel high).
  3. `report.html`: the section "Why: each rule and the evidence behind it" in the sales summary. Code writes it; no model writes it.
  4. A run older than this ADR has no `rule_evidence`: a label rule (R06, R07) shows its labels' cited items, and the first rule shows the decision's supporting items.
  5. *After the Codex review* (gpt-6.1-sol, high; five findings, all accepted). An old run attaches no items to a rule whose link is not known (it said that the first rule used all the supporting items); the report says the link is not recorded. The R03 text is neutral (a conflict that cannot change the tier keeps it). A revision sets `rule_evidence` to empty (its initial rules no longer matched). M01 shows the travel or growth label that raises the priority. "Reads the form numbers" is shown only for R08, M01, M03 and M05; other rules without items say that no item is recorded.
- **Consequences:** The sales person can follow each rule to its sources. The model's labels and notes are shown also when code decided against them (P-025: contradictions `minor`, R03 by code).

## ADR-022: The careers page from both hosts (www and apex)

- **Status:** Accepted (2026-12-12). The candidate approved it after the live batch `20261211T234602Z`.
- **Context:** P-019 lost R06 in that batch. Tavily gives `cloudnc.com/careers` without the open roles and `www.cloudnc.com/careers` with 7 roles in 3 countries. The site map step retrieved only the first copy. The second copy was retrieved only when the research agent selected it (runs `200626Z` and `224146Z`, not `234602Z`).
- **Decisions:**
  1. The site map step extracts the careers page from `<domain>` and from `www.<domain>` (`MAX_SEED_PAGES` 5 to 6). Another subdomain has no second copy. `MAX_EXTRACTS` stays 14.
  2. If two copies of a page have the same text and the same publication date, the extraction stage reads one of them and records a warning.
  3. *After the Codex review* (gpt-6.1-sol, high; four findings, all accepted). A careers page that is the "about" pick (`/company/careers`) also gets its second copy. The publication date is part of the copy check, because the phone mask hides an ISO date. A copy is skipped only after a valid result of the first copy. `current_roles` counts only the copy with the most roles, because one role can have two wordings on the two copies.
- **Consequences:** At most one more page extract in the site map step, so the agent has one less. No policy, rubric or prompt change. The agent still selects its own searches, so other differences between runs can remain.

## ADR-023: A supported baseline with unknown growth says so, and the LinkedIn page choice stays

- **Status:** Accepted (2026-12-12). The candidate approved both points after the live batch `20261211T234602Z`.
- **Context:** 8 rows got R10 in that batch. All 8 had growth `unknown`, and 7 had the misalignment risk `unlikely`. A reader can think that the system examined growth and found none. Separately, some companies have more than one LinkedIn page, and the agent selects which one to read.
- **Decisions:**
  1. Policy v1.7: R10 on a Tier 2 or Tier 3 baseline with growth `unknown` adds the reason code `GROWTH_UNKNOWN`. It gives an uncertainty, the risk `unknown` in place of `unlikely`, and the text "Growth is not known." in the report. A risk of `possible` (near a limit) stays.
  2. Tier 1 is left out: it has no higher tier, so unknown growth does not matter for it (the same limit as R06).
  3. It does not set `provisional`. Growth was `unknown` in 23 of 28 rows, so almost all rows would be provisional and the flag would have no meaning. The tier and the follow-up do not change.
  4. *After the Codex review* (gpt-6.1-sol, high; one finding, accepted). The "Why" section shows the unknown growth label and the model's note for R10.
  5. The LinkedIn page choice does not change. In the stored live runs of the development rows, it changed no tier; only R12 on P-019 comes and goes (114 employees, or the range 51-200). Code that guesses a page from the company name can select another company with the same name, and a wrong large count can give a wrong upgrade.
- **Consequences:** Known limit: R12 can change between runs for a company with two LinkedIn pages. The holdout rows were not examined.

## ADR-024: An employee count search, the about page as an identity check, and no search date for a page that lists roles

- **Status:** Accepted (2026-12-12). The candidate approved the three changes after the live run `20261212T091452Z` (8 development rows).
- **Context:** P-025 went from review to upgrade, because the agent did not find the 2026 statement "fewer than 100 employees"; only LinkedIn (172) was left. P-003 got R02: its home page text does not contain the company name, and the result then depended on the quote that the model selected. P-009: the search dated the careers page 2024-11-27, so 12 open roles were stale.
- **Decisions:**
  1. After the job board step, code makes one search, "<company name> number of employees", limited to the official domain, and extracts the first result (`ResearchSession.headcount`, research prompt v1.5). If that page is already extracted, nothing more is read.
  2. The identity check by code (`home_identity`) also reads the extracted about pages of the official domain. A news page does not count. A parked home page still gives no identity.
  3. A page that lists the open roles (the careers page or a job board root) gets no publication date from a search (`job_listing`, source_quality v1.6), so its roles are "observed open" (ADR-019). The date of a single job page still counts. A URL with a query can be one role, so it keeps its date.
  4. *After the Codex review* (gpt-6.1-sol, high; three findings, all accepted). An about page must have an exact about name and no story segment: `/blog/company-acquisition` could confirm an acquired company. A search alias of a listing page does not add the date again. A labelled date in the text of a listing page still counts, because a careers URL can show one role.
- **Consequences:** One search and at most one page of each row's fixed budgets go to the employee count, so the agent has less. The count search makes the statement more probable, not certain: only the first result is read. Other facts on a careers page (growth, footprint) also lose the search date and get unknown freshness. An about page that names a company which its owner acquired can still confirm that company (a name match, not an ownership check).

## ADR-025: Count a role once, read more job boards, and do not call missing spend data a contradiction check failure

- **Status:** Accepted (2026-12-12). The candidate approved the seven fixes after the live batch `20261212T101219Z`.
- **Context:** An audit of the 28 stored rows (no model call). P-007 got R06 on 2 roles that the code counted as 4, and lost R11 because OpenAI gave `contradictions: unknown` ("no direct travel-spend source is available"); the label was `unknown` on 10 rows (2 in the batch before). P-011: 12 roles on Personio, 0 counted. P-003, P-004, P-016 and P-020: the Ashby board page had no text. 32 job pages of other companies in 8 rows. 23 of 36 failed page extractions in all runs stopped at the turn limit.
- **Decisions:**
  1. *One role, two wordings* (`current_roles`). A title that starts with a title of another page, or the other way, is the same role. Titles of one page stay separate.
  2. *Personio and Teamtailor* (`TENANT_BOARDS`). The company slug is the first host label. The job search includes them.
  3. *The company's own board.* A board is the company's when its slug matches (ADR-019) and one of its retrieved pages names the company. Then its hiring and footprint items of scope `unknown` become `entity`. The model set this scope almost at random (NexGen Cloud: 243 of 382 items `unknown`). Other facts on the board keep the scope of the model.
  4. *A board page without text.* The job step extracts up to 4 single job pages of that board from the same search, and leaves 3 extracts for the later steps.
  5. *`fill`* extracts job pages of this company's board only.
  6. *Rubric `contradictions` v1.5.* Missing evidence is not a reason for `unknown` when the entity is confirmed and no item disagrees. `unknown` stays for an entity that is not confirmed and for items that disagree without a clear scope or date. The policy gate does not change: `unknown` still fails it.
  7. *Headcount forms* (`source_quality` v1.7). The code also reads "NUMBER OF EMPLOYEES 27,000" and "8 highly skilled employees". A year, a range or a row of numbers after "number of employees" fails closed. Extraction prompt v1.5: "over 40" is 40, not 41.
  8. *Extraction limits:* 3 turns and 30,000 tokens (2 and 20,000 before).
  9. *After the Codex review* (gpt-6.1-sol, high; four findings, all accepted). The count, the range and the maximum share one pattern of headcount words: "fewer than 200 highly skilled employees" had become a count of 200 and an R05 upgrade. The board check covers only hiring and footprint items, also when the model set `entity`. The rubric asks for no disagreement between items, not only with the lead inputs. Long white space cannot make the count search slow. Also: "Number of employees: 2025" is no longer a count (an older gap).
- **Consequences:** Replay on the stored batch (no model call): P-007 loses R06, P-011 has 13 roles, no other decision changes. Known limits: two different roles on two pages count once when one title starts with the other (too low, not too high). Decision 6 lets more headcount changes pass the gate; a tier change still needs human approval. The board of a same-name company with the same slug passes decision 3; an official link to the board would close this. The cause of the turn limit stops is not proven. Decisions 4, 6, 7 (prompt) and 8 need live runs.

## ADR-026: The contact page as an identity check

- **Status:** Accepted (2026-12-12). The candidate approved the change after the live run `20261212T110854Z`.
- **Context:** P-026 went from upgrade (R05) to R02. The home and about pages do not name the company. The contact page says "Retail Merchant Services Ltd." and was read, but the model gave no identity item from it in that run. The same occurred in `20261211T200626Z`.
- **Decision:**
  1. `home_identity` also reads the extracted contact page of the official domain. The name must have its legal form there ("Ltd", "Limited", "PLC" and so on).
  2. *After the Codex review* (gpt-6.1-sol, high; two findings, both accepted). The first version also read privacy, terms and legal pages. They also name processors, group companies and former owners, so they are out. Before the about or contact name, the path can have only a locale or an about name: `/customers/acme/contact` does not count.
- **Consequences:** Offline check on four stored live runs: P-026 is confirmed in the two runs where it was uncertain; P-013, P-022, P-023, P-024 and P-039 do not change. The check works only when the run extracted the contact page. The final URL after a redirect is not known, so a redirected contact page is not detected. A confirmed entity can bring back an upgrade, which still needs human approval.

## ADR-027: The sufficiency label does not block a validated headcount

- **Status:** Accepted (2026-12-12). The candidate approved the change before the holdout batch.
- **Context:** Live run `20261212T112322Z` (P-026, development split). Code confirmed the entity and found 176 employees on the LinkedIn page. OpenAI gave `evidence_sufficiency: insufficient`, so R05 did not match. Earlier live runs gave `partial` and the upgrade. The label judges the evidence for all dimensions, and two of its choices overlap when there is only one source. Thus one unstable label decided the tier.
- **Decision (policy v1.8):** R05, and R11 from a headcount, pass with each `evidence_sufficiency` label. These checks stay: the code validation of the value, the confirmed entity (R02), a headcount conflict (R03), the contradictions gate and human approval. A booking value (R04, P02) still needs `sufficient`. With `insufficient`, R09 also matches and the decision stays provisional.
- **After the Codex review** (gpt-6.1-sol, high; one finding, accepted). A booking value that the gate rejects could hide an R03 headcount conflict (for example 200 against "fewer than 100 employees"), and R05 then gave an upgrade. `resolve` now uses the entered GBV for this check when the gate rejects the booking value. The defect was also there with `partial`.
- **Consequences:** This changes MASTER_PLAN §9, which asks for sufficiency for a headcount upgrade. The reason comes from a development row only; no new holdout output was examined. Known limit: the contradictions label also changes between runs, and it can still block an upgrade.

## ADR-028: Production design: outbox by stream, golden set and feedback loop (design only)

- **Status:** Proposed (2026-12-12). Nothing is deployed (ADR-012 stays). The candidate asked for a production-level design in the presentation.
- **Context:** The first design said "outbox" but did not name the trigger. It also let each sales answer become a label, which is wrong: a person who sees a recommendation tends to agree with it.
- **Decisions:**
  1. *One write, one trigger.* The intake Lambda writes decision v1 and an outbox record in one DynamoDB transaction. DynamoDB Streams and an EventBridge Pipe with a filter send only outbox records to the event bus. The intake does not publish. The workflow saves v2 and v3+ in the same way.
  2. *Delivery can repeat.* Consumers use fixed event and task keys and conditional writes. The CRM gets the same key, so a repeat updates the task. Events carry a type: a new lead or new activity starts the workflow, and only v2 and later go to the CRM. The design does not claim exactly-once processing from end to end.
  3. *Research runs on AgentCore Runtime* (15 minutes for a synchronous request). Short stages are Lambdas. Step Functions passes S3 keys and hashes (the limit is 256 KiB for each state).
  4. *A golden set with blind labels* (two reviewers, adjudication, "unknown" allowed, locked versions, split by company group and time) gives accuracy. An AE approval is feedback, not a label.
  5. *Controlled release only.* Feedback and later outcomes are two separate inputs to a problem list. A change goes back to production only after regression tests, the golden set and an approval by a person.
  6. *After the Codex review* (gpt-6.1-sol, high; six findings, all accepted). The dead-letter queue does not see a workflow that starts and then fails, so an alarm and a daily check find failed or unfinished executions. The metric definitions name the cases with a known label and a decision.
  7. *Event status with an expiry time.* A conditional write sets an event from pending to processing, with the worker and an expiry time, and then to completed. Failed or expired work can start again. Only a completed event returns the stored decision. A lock without an expiry time is not sufficient, because a stopped worker would block the event.
  8. *Page text goes through Bedrock Guardrails in a separate call* (ApplyGuardrail) before the research model reads it, because the built-in prompt attack filter does not check tool results.
- **Sources (read on 2026-12-12):** AWS documentation on DynamoDB transactions, EventBridge Pipes (DynamoDB source and targets), Step Functions quotas and workflow types, AgentCore limits and evaluation types, and ApplyGuardrail. The links are on the slide `aws-why`.
- **Open points:** The documentation page on Pipes targets says that a custom event bus is not supported as a pipe target, so the design uses the default bus. Check this, the Region, the models, the quotas and the cost before a build.

## ADR-029: Reassessment after signup is a separate workflow (design only)

- **Status:** Proposed (2026-12-12). Nothing is deployed (ADR-012 stays). It replaces one part of ADR-028 item 2: new activity does not start the research workflow.
- **Context:** In ADR-028, a new lead and new activity started the same workflow. Each activity event could then start the research agent and the LLM calls again. The reassessment rules in the PoC (`feedback/reassessment.py`) need no LLM and no research.
- **Decision:** Product activity and CRM answers go to a reassessment Lambda. It loads the effective tier and the decision at signup, runs the same rules and saves a new decision version with an outbox record. A refresh of old evidence is optional and goes through the normal workflow. The background workflow keeps three separate AI stages: research (Strands on AgentCore Runtime), extraction (one Bedrock call for each page) and assessment (one Bedrock call).
- **Consequence:** The cost of one activity event does not include a model call. A headcount that changed after signup is found only by a refresh.
