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
| AWS account | **Blocked** | The CLI `default` profile is the wrong account. The candidate will configure the correct account. Do not run AWS calls until then. |
| Bedrock model access | **Blocked** | Depends on the AWS account. Check model access and region after the account is set. |
| Tavily | **Blocked** | `TAVILY_API_KEY` is not set. |
| Jev | **Blocked** | No key in the environment. The candidate confirmed that Jev access exists. |

### Deviations

- None. The candidate considered OpenAI in place of Bedrock and decided to start with Bedrock (see `docs/decisions.md`, ADR-001).

### Next

- Phase 1: dataset profile and baseline rule check. This step needs no credentials.
