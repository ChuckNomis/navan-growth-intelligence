# Architecture decision records

Each ADR has a status, the context, the decision and the consequences.

## ADR-001: Start with Bedrock as the authoritative model provider

- **Status:** Accepted (2026-12-10)
- **Context:** MASTER_PLAN §5 makes Bedrock the default provider and Jev a shadow provider. The candidate considered the OpenAI API in place of Bedrock.
- **Decision:** Keep Bedrock as the plan says. Keep the model provider behind the classifier interface, so that a change to OpenAI stays local to one adapter.
- **Consequences:** Bedrock needs the correct AWS account and model access. If access fails, review this ADR. An OpenAI change also affects Bedrock Guardrails (§11) and must have a replacement for it.
