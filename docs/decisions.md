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
