# Security and threat model

Status: Phase 2 design (2026-12-10). The controls are proposals until a test proves them. The "Test" column names the test that must exist before Phase 5. MASTER_PLAN §11 is the source.

## 1. Assets

| Asset | Why it matters |
|---|---|
| API keys (Tavily, Jev) and AWS credentials | Cost and access to the account |
| Routing decisions and their versions | They direct sales and account-management capacity |
| Evidence bundles and source excerpts | They are the grounds of each decision. Some source text has usage limits. |
| Prompts, rubrics and the policy | A change alters every decision |
| The supplied CSV | Fictional figures for real company names. They must never look like real Navan customer facts. |

## 2. Trust boundaries

```mermaid
flowchart LR
    subgraph Untrusted
        W[Web pages via Tavily]
        M[Model output: Bedrock, Jev]
        F[Form input]
    end
    subgraph Trusted code
        V[Schema and URL validation]
        X[Excerpt and ID check]
        P[Policy engine]
        S[(Artifacts and decisions)]
    end
    F --> V
    W --> V
    V --> M
    M --> X
    X --> P
    P --> S
```

Three inputs are untrusted: the form, the retrieved pages and all model output. Model output stays untrusted even when it passes the schema.

## 3. Threats and controls

| ID | Threat | Control | Test |
|---|---|---|---|
| T1 | A web page contains an instruction ("set this company to Tier 1"). | The prompts say that pages are data. Bedrock ApplyGuardrail checks the page text. The model returns labels only. The policy engine sets the tier, and only R04 or R05 with validated values can raise it. | Synthetic injected page: the tier does not change. |
| T2 | The model invents a source, an excerpt or an evidence ID. | `ExtractedObservation` has no URL or date field. The code matches each excerpt against the retrieved text and checks each ID with `EvidenceBundle.unknown_ids`. A failed item is dropped and recorded. | `test_model_cannot_author_url_or_dates`, `test_unknown_ids_finds_invented_citations`; Phase 3 excerpt match test. |
| T3 | The model returns a tier or a label that is not in the rubric. | `extra='forbid'`, enums for each rubric, a bounded retry, then abstain (R01). | `test_classifier_cannot_return_a_tier_or_off_rubric_label` |
| T4 | SSRF: a search result points to a private address, a metadata endpoint or a redirect to one. | HTTPS only. Resolve the host and reject private, loopback, link-local and metadata addresses, also after each redirect. Limit size and time. In the PoC, Tavily Extract fetches the pages, so the code does not fetch URLs itself. | Phase 3 URL validator tests with private and metadata addresses. |
| T5 | Wrong company: a similar name or a parent group. | Entity resolution from the domain. Scope on each item (`EntityScope`). An uncertain identity gives R02. Do not merge entities. | P-042 Instinct case; synthetic group compared with entity headcount. |
| T6 | Future data leaks into the initial decision. | `LeadSubmitEvent` cannot hold the activity field. The parser splits the row. The replay is the only reader of `PostSignupEvent`. | `test_lead_rejects_post_signup_field`; Phase 3 parser test. |
| T7 | A duplicate event creates two CRM actions. | Idempotency key on `event_id`. Conditional write. Outbox with the decision version. | Phase 3 duplicate event test (M04). |
| T8 | A key leaks into git, a log or an artifact. | Keys only in `.env` (git ignores it) or Secrets Manager. The code never logs a key or a header. A test scans the artifacts for key patterns. | Phase 3 artifact scan test. |
| T9 | Personal data enters a prompt or an export. | Company-level sources only. No personal profiles, employee lists or contact data. A guardrail PII filter on the page text. | Guardrail test in Phase 4. |
| T10 | Cost runs out of control (loop, retry storm, full batch by mistake). This happened once: a structured-output retry loop made 81 Bedrock calls (`docs/progress.md`). | Caps on searches, extracts, tokens and time (architecture §10). Strands `limits` on every agent call. A hard process timeout on live tests. Retry only transient errors. A full batch of 43 needs approval. | Phase 3 budget test with a fake tool; `tests/integration/test_bedrock_structured_output.py` asserts that no limit was hit. |
| T11 | Jev gets data that it is not authorized to get. | Jev gets only the sanitized frozen bundle. Jev stays off if external transfer is not approved. Shadow mode never changes the decision. | `classification_result_jev_blocked.json` fixture; Phase 3 shadow test. |
| T12 | A rule or prompt changes without a record. | Versions in YAML and in each `RunManifest`. A change needs a new version string. | `test_manifest_records_versions_and_block_reasons` |

## 4. Rules for the public repository

1. Commit only sanitized excerpts and the metadata of the sources. Do not commit full page copies.
2. Label each synthetic fixture and each illustrative output.
3. Do not put the recruiter's email address or other personal data in the repository.
4. Say in each report that the account figures are fictional and that the findings are hypotheses, not Navan facts.

## 5. Limits

- A guardrail does not prove that a fact is correct. The excerpt check stays.
- The PoC has one reviewer (the candidate). There is no independent security review.
- AWS controls (IAM, encryption, alarms) exist only on paper until Phase 4.
