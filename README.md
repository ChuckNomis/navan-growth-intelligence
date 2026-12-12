# Navan Growth Intelligence

Home assignment "From Signup Signals to Growth Opportunities" (AI Solutions Engineer, Growth AI Solutions). Candidate: Nadav Simon.

The system reads one signup, does research on the public web, and recommends a tier and a next action for Sales. A language model finds and assesses the evidence. Fixed rules decide. A person must approve each tier change.

It is a local proof of concept. Nothing is deployed on AWS. All account figures are fictional, and the company names are real.

## Start here

| You want to see | Open |
|---|---|
| The presentation | [presentation/navan-growth-deck.pdf](presentation/navan-growth-deck.pdf) |
| All 43 recommendations | [evaluations/results/final_v1.8.md](evaluations/results/final_v1.8.md) |
| One full run, from signup to decision (Attio) | [artifacts/20261212T113430Z/P-002/](artifacts/20261212T113430Z/P-002/) |
| The prompts and the scoring guides | [prompts/](prompts/), [rubrics/](rubrics/) |
| The routing rules | [policies/routing_policy.yaml](policies/routing_policy.yaml) |
| How the agent and the LLM calls work | [src/navan_growth/research/README.md](src/navan_growth/research/README.md) |
| The design decisions | [docs/decisions.md](docs/decisions.md) |

Each run folder has a `report.html` for Sales. GitHub shows the source of an HTML file, so download the report and open it in a browser.

## Replay without paid calls

You need Python 3.12 or later. These commands call no model and no search tool.

```bash
pip install -e ".[dev,research]"
pytest
python -m navan_growth replay --run-id 20261212T113430Z
python scripts/final_results.py
python scripts/compare_providers.py
```

- `replay` adds the activity after signup to the 15 evaluation prospects. It writes `post_signup_revision.json` and updates each report.
- `final_results.py` calculates all 43 decisions again from the stored evidence.
- `compare_providers.py` compares the two models on the same evidence.

## Run it live

A live run calls OpenAI, Tavily and Jev, and it costs money. Copy `.env.example` to `.env` and write your keys in `.env`. Never write a key in `.env.example`, because Git tracks that file.

```bash
python -m navan_growth run --scenario P-002 --provider shadow --research live
```

## How it works

1. Code reads the signup and calculates the tier with today's rule.
2. A Strands agent with two read-only Tavily tools finds public company pages (`src/navan_growth/research/`).
3. The model copies facts from each page. Code checks that each quote is on the page, and then it freezes the evidence.
4. The model answers seven fixed questions about the evidence (`src/navan_growth/classification/`). It never selects a tier.
5. Fixed rules select the tier, the next action and the approval flag (`src/navan_growth/routing/`).

## Known limits

- No accuracy figure exists, because no sales expert has labeled the prospects yet.
- 30 of the 43 decisions are provisional. Data is missing, old or in conflict.
- The proposed upgrade for Healf (P-006) is disputed. An investor page says "fewer than 100 people", and the rules did not use it.
- The 15 evaluation prospects are only partially independent: Attio had three earlier runs, and all 43 rows were seen before the split.
- Retail Merchant Services (P-026): the rules changed after its run. Its stored report shows the earlier recommendation.

## Files

| Path | Content |
|---|---|
| `MASTER_PLAN.md` | Design and execution brief |
| `data/prospects.csv` | The supplied prospects, not changed |
| `src/navan_growth/` | The pipeline and the command line |
| `artifacts/<run>/<prospect>/` | Each stored run: input, sources, evidence, model answers, decision, versions and report |
| `docs/` | Architecture, decisions, evaluation design and progress |
| `presentation/` | The deck and its build script |
