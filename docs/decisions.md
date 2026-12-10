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
