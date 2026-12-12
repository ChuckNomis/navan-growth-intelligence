# Architecture

Status: Phase 2 design (2026-12-10). Nothing in this file is deployed. Each part has a label: **Implemented**, **PoC (Phase 3–4)** or **Design only**. The contracts are in `src/navan_growth/domain/schemas.py`. The ADRs are in `docs/decisions.md`.

## 1. Scope labels

| Part | Label | Proof |
|---|---|---|
| Domain contracts (Pydantic v2), classifier interface, rubric loader | Implemented | `tests/unit/test_schemas.py` with synthetic fixtures |
| CSV parser, baseline, decision engine, replay, CLI, HTML report | PoC (Phase 3) | Unit tests, local artifacts |
| Strands research agent with Tavily Search and Extract | PoC (Phase 3) | Live trace, if the Tavily key is set |
| Bedrock extraction and classification | PoC (Phase 3) | Live run in `us-east-1` |
| Jev classifier in shadow mode | PoC (Phase 3), blocked until the key is set | Live comparison or a recorded block |
| Step Functions Standard, Lambda handlers, S3, DynamoDB | PoC (Phase 4), only with approval | `cdk synth`; deployed run only with approval |
| Bedrock Guardrails | PoC (Phase 4) | ApplyGuardrail tests |
| EventBridge, CRM write, AgentCore, online evaluation, sales capacity | Design only | Diagrams and contracts |

## 2. Production design

```mermaid
flowchart TD
    A[lead_submit] --> G1[API Gateway]
    G1 --> B[Intake Lambda: validate, baseline, cache lookup]
    B -->|response, before research starts| A
    B -->|one transaction: decision v1 and outbox| D[(DynamoDB)]
    D -->|stream| P[EventBridge Pipe: outbox records only]
    P -.->|not delivered| Q1[SQS dead-letter queue]
    P --> E[EventBridge bus]
    E -->|new lead| F[Step Functions Standard: check event status and load]
    F --> G{Fresh evidence in cache?}
    G -->|no| H[Strands research on AgentCore Runtime, Tavily]
    H --> X[Bedrock extraction: one call for each page]
    X --> J[Schema, excerpt, number and entity checks]
    J --> I[(S3: frozen EvidenceBundle)]
    G -->|yes| K[Bedrock classifier]
    I --> K
    I -.-> L[Jev classifier, shadow only]
    L -.record only.-> N[Evaluation]
    K --> M[Deterministic policy engine]
    M -->|conditional write: v2, v3+ and outbox| D
    E --> C[CRM Lambda: one open task]
    C --> R[AE review in the CRM]
    R -->|authenticated answer and reason| T
    S[Product use and sales outcomes] --> T[Reassessment Lambda: effective tier and rules, no LLM]
    T -->|new version and outbox| D
    T -.->|optional: refresh old evidence| E
    T --> O[(S3: sales answers and outcomes)]
    O -.-> N
    I -.-> N
```

- Activity after signup does not start the research workflow. A separate Lambda runs the reassessment rules (ADR-029).
- Bedrock Guardrails screen the page text in a separate call before the research agent or the extraction LLM reads it.
- The sync path makes no network call to Tavily or a model. It reads only the form, the cache and the deterministic rules.
- The enrichment path is asynchronous. It never blocks the signup.
- The policy engine is the only part that sets the tier, the tier action and the follow-up.
- The intake does not publish an event itself. The stream of the saved outbox record is the only trigger (ADR-028).
- The recommended tier and the effective tier are separate fields. Only an approved review answer changes the effective tier.
- The same design, as slides: `presentation/deck/slides/production.html` and `state-machine.html`.

## 3. Synchronous and asynchronous paths

```mermaid
sequenceDiagram
    participant Form as lead_submit
    participant Sync as Intake (API Gateway, Lambda)
    participant DB as DynamoDB
    participant Bus as EventBridge (stream and pipe)
    participant SF as Step Functions
    participant CRM as CRM (mocked)
    Form->>Sync: LeadSubmitEvent
    Sync->>Sync: validate, baseline, cache lookup
    Sync->>DB: one transaction: RoutingDecision v1 and outbox record
    Sync-->>Form: RoutingDecision v1 (provisional if inputs are missing)
    DB->>Bus: outbox record: new lead
    Bus->>SF: start enrichment
    SF->>SF: research, extract, classify, route
    SF->>DB: conditional write: RoutingDecision v2 and outbox record
    DB->>Bus: outbox record: decision v2
    Bus->>CRM: one open task (only if tier action or follow-up changed)
```

Decisions:

1. The decision at the lead_submit moment is the baseline with flags (missing, near a threshold, discrepancy). It uses cached evidence only if the evidence is inside its freshness window.
2. A new domain without a cache gets a provisional baseline. The system does not claim that it has external evidence.
3. The enrichment writes version 2 of the decision. Version 1 stays in the record.
4. Assumption: Navan does not need the enriched route before the signup response. If it does, start the research when the user types the domain, or use a strict synchronous deadline and fall back to version 1.
5. Measure the sync latency and the enrichment time separately.

## 4. PoC flow

```mermaid
flowchart LR
    A[data/prospects.csv row] --> B[LeadSubmitEvent]
    A --> C[PostSignupEvent, held back]
    B --> D[Baseline]
    D --> E[Research: live, frozen or off]
    E --> F[EvidenceBundle, frozen]
    F --> G[Bedrock]
    F --> H[Jev, shadow]
    G --> I[Policy engine]
    I --> J[RoutingDecision v1]
    J --> K[artifacts/run_id/scenario_id/]
    C --> L[Replay]
    J --> L
    L --> M[DecisionRevision]
    M --> K
```

The local CLI and the Lambda handlers call the same functions in `src/navan_growth/`. The handlers are thin wrappers (ADR-006).

## 5. Step Functions workflow (PoC, Phase 4)

**Superseded (2026-12-12):** this table is the first Phase 4 plan, and it is not built. The current design is in section 2, ADR-028 and ADR-029: research on AgentCore Runtime, a separate extraction stage, and the outbox stream in place of the Emit task.

| State | Type | Retry | Catch |
|---|---|---|---|
| Ingest | Task (Lambda) | None. A validation error is final. | Fail with `INVALID_INPUT` |
| CheckIdempotency | Task (DynamoDB conditional put) | 2 times, throttling only | A duplicate goes to ReturnStored |
| Baseline | Task (Lambda) | None. It is deterministic. | Fail |
| Research | Task (Lambda, timeout 120 s) | 2 times, exponential backoff with jitter, transient errors only | Go to Classify with an empty bundle and `research_completeness: failed` |
| Classify | Parallel: Bedrock, Jev | 1 time each, transient errors only | Each branch returns a non-ok `ClassificationResult`. Jev cannot fail the workflow. |
| Route | Task (Lambda) | None | Fail and alarm. The sync version 1 stays. A provider failure is not a Route error: Route applies R01 to the non-ok `ClassificationResult`. |
| Persist | Task (S3 put, DynamoDB conditional put) | 3 times | Fail and alarm. Do not send an event. |
| Emit | Task (EventBridge, mocked) | 3 times | Dead-letter queue |

The state passes S3 keys and hashes, not page text. A Step Functions payload has a size limit (verify the current quota in Phase 4).

## 6. Post-signup state machine

```mermaid
stateDiagram-v2
    [*] --> Provisional: lead_submit, missing input
    [*] --> Decided: lead_submit, inputs complete
    Provisional --> Decided: enrichment v2
    Provisional --> Provisional: research failed
    Decided --> Monitoring: decision stored
    Provisional --> Monitoring: decision stored
    Monitoring --> Monitoring: P01 no record / P03 low sample / P06 confirm
    Monitoring --> FollowUp: P05 growth / P07 near threshold
    Monitoring --> Investigate: P04 decline / P02 gate fails
    Monitoring --> ApprovalPending: P02 qualified crossing
    FollowUp --> Monitoring: sales outcome recorded
    Investigate --> Monitoring: review done
    ApprovalPending --> Decided: human approves (new version)
    ApprovalPending --> Monitoring: human rejects
```

- Checkpoints: 7, 30, 60 and 90 days (proposal, MASTER_PLAN §10). The PoC has only the 30-day record.
- Each revision points to the prior decision version. The prior version is immutable.
- A tier change needs human approval and respects the 30-day cooldown (policy `revision_parameters`).
- A record with zero activity and a missing record are different states. Only a missing record is P01.

## 7. Storage and versions

| Item | PoC (local) | Production design | Key |
|---|---|---|---|
| Run artifacts | `artifacts/<run_id>/<scenario_id>/*.json`, `report.html` | S3, encryption and versioning on | `run_id`, `scenario_id` |
| Evidence bundle | `evidence.json` in the run folder; frozen copies in `evaluations/datasets/frozen/` | S3, write once | `bundle_sha256` |
| Decision versions | JSON files, one per version | DynamoDB: partition `company_id`, sort `decision#<version>` | `decision_id`, `version` |
| Idempotency | JSON index file | DynamoDB conditional put `attribute_not_exists`; states `pending`, `completed`, `failed`, with `attempt` and `updated_at` | `event_id` |
| Evidence cache | None in the PoC | DynamoDB with TTL; the code also checks the freshness window | `canonical_domain` + evidence type |

Version rules:

1. Each `RunManifest` records the versions of the schema, the routing policy, each rubric, each prompt and the model IDs.
2. A hash is SHA-256 of canonical JSON: `model_dump(mode='json')` without the digest field itself, keys sorted, compact separators, UTF-8 (`canonical_sha256` in `schemas.py`). `EvidenceBundle` checks its own digest when it loads, and `verify_sha256()` checks it again before a stage reads it, because nested lists can change after validation.
3. A change to a rubric, a prompt or the policy needs a new version string. Old results stay linked to the old version.
4. Decisions are append-only. A revision writes a new version with `previous_decision_id`. It does not change the old version.
5. Raw retrieved pages stay out of git (`artifacts/**/raw/`). Only sanitized excerpts go into committed examples.

## 8. Idempotency and event order

| Case | Behavior |
|---|---|
| Same `event_id` again, state `completed` | M04: return the stored decision. No new action, no new CRM event. |
| Same `event_id` again, state `pending` | Do not start a second run. Return the sync version 1 and "in progress". A pending record older than the workflow timeout counts as `failed`. |
| Same `event_id` again, state `failed` | Start a new attempt with `attempt + 1` on the same idempotency record (conditional update on the old attempt number). |
| Same domain, new `event_id`, no new input | Reuse the fresh evidence. Re-evaluate only if an input changed materially. |
| Same domain, different business unit | Do not merge. Mark the entity `uncertain` and send to research review. |
| Revision older than the stored version | Ignore it and log `STALE_REVISION`. A conditional write on `version` stops a lost update. |
| Post-signup event before the initial decision exists | Hold it until the initial decision is stored. The initial decision never reads it. |
| CRM side effect | Send through an outbox with the decision version as the deduplication key. |

## 9. Fallback

The system always returns a decision. When a part fails, the decision is the baseline or the last approved version, with an explicit status.

| Failure | Decision | Status and reason |
|---|---|---|
| Tavily key missing or Tavily outage | Baseline, provisional if the baseline is | Research `blocked` or `failed`; `research_completeness: failed` |
| A page fails the URL check or a guardrail | The page is missing, not evidence | `RetrievalStatus.blocked`, reason kept |
| Extraction output invalid after 1 retry | Evidence from that source is dropped | Warning in the trace |
| Excerpt does not match the retrieved text | The item is dropped from the decision | `excerpt_mismatch` kept in the bundle for the audit |
| Bedrock timeout, invalid output or guardrail block | R01: baseline, `provisional: true` | `PROVIDER_UNAVAILABLE`, status `degraded` |
| Jev unavailable or not authorized | No change. Jev is shadow only. | Jev stage `blocked` with the reason |
| Policy engine error | No decision is written. Alarm. | Workflow `failed`. The sync version 1 stays. |

## 10. Budgets (proposals, not measurements)

These are caps for Phase 3. Measure the real values and replace this table with the measurements. The current limits are in the code: 10 searches, 14 pages and 240 seconds for research, 100,000 input tokens for extraction (ADR-013, ADR-015).

| Item | Proposed cap | Basis |
|---|---|---|
| Sync path latency | p95 under 300 ms | No network calls. Deterministic code and one cache read. |
| Research | 6 searches, 8 extracts, 2 follow-up queries, 120 s | MASTER_PLAN §6.1 |
| Extraction input | 40,000 tokens for each lead | 8 extracts at about 5,000 tokens each, after trimming |
| Classification | 8,000 input and 1,500 output tokens for each provider call | 7 rubric questions and the bundle. Measured once on the 2-item synthetic bundle (Claude Haiku 4.5, 2026-12-10): 6,293 input, 1,121 output tokens, 7 s. A real bundle is larger. |
| Strands call limits | `turns` 3, `structured_output_attempts` 2, `total_tokens` 100,000 for each classifier call (30,000 failed on an 86-item bundle, run `20261211T113104Z`). `total_tokens` is checked before the next call, so it is a soft cap. | Without limits, a schema error made Strands retry with a growing context: 81 calls and 2.5M input tokens before the run was stopped (2026-12-10). Every Strands call sets `limits`. |
| Classifier timeout | 30 s for Bedrock and Jev; 60 s for OpenAI, which reasons (ADR-017). OpenAI output: 2,000 answer + 8,000 reasoning tokens | Bounded retry: 1 |
| End-to-end enrichment | p95 under 180 s (a target: no deadline enforces it) | Research plus 2 model stages. Measured live: 66 s to 160 s for each row (2026-12-11). |
| Model cost for each lead | About 0.08 USD with Claude Haiku 4.5 at the caps | Calculated: (40,000 + 8,000) × 1.10 / 1M + (4,000 + 1,500) × 5.50 / 1M, list prices in `docs/progress.md`. Not measured. |
| Tavily cost for each lead | 8 to 16 credits at the caps: 0.06 to 0.13 USD at 0.008 USD for each credit | 6 searches at 1 (basic) or 2 (advanced) credits, 8 extracts at 1 or 2 credits for each 5 successful URLs. Prices from tavily.com/pricing and docs.tavily.com, read on 2026-12-10. The free plan gives 1,000 credits each month, which covers 43 leads at 16 credits (688). |
| Full batch of 43 rows | About 3.60 USD model cost at the caps, plus Tavily | Needs approval from the candidate before the run (CLAUDE.md). |

The cost line does not include the Strands research agent's own model calls, retries or the Jev shadow call. Measure these before a paid batch. The 180 s end-to-end cap does not include retry time. The extraction output cap in the cost line is 4,000 tokens. A reasoning model (Ergo) counts hidden reasoning as output, so its real cost is higher.
