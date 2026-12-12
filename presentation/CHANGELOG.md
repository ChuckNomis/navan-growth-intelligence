# Deck changelog

## 2026-12-12: a simpler AI section

Source: the revision brief "Simplify the AI story". No new experiment, model call, rule change or deployment.

**Structure.** 19 main slides (was 20) and 31 appendix slides, with the divider (was 30). The total stays at 50.

- `flow` has three groups: Research, Evidence, and Assessment and routing. Extraction stays a separate LLM stage. The slides call the fill step "supplemental retrieval".
- `agent` has one large diagram of the tool-calling loop, with the context, the exit and two short blocks: agent autonomy and application controls.
- `assess` has one Quantum Motion example with two of the seven answers, the validation, the decision and the four key business rules.

**Moved to the appendix.**

| Content | Now on |
|---|---|
| The complete `evidence` slide: previews, extraction output, validation counts, reasons for separate calls | `evidence`, after `research-trace` |
| The Attio searches, and the reasons for fixed steps, an agent and a fill step | `research-trace` |
| The uncertainty text, and the reasons for the data that is not in the input | `prompt-full`, which already had all seven answers |
| "A valid structure does not prove correct reasoning" | `contract` |
| The reason for labels in place of a tier | `rules` |

## 2026-12-12: how the AI stages work, and why

Source: the revision brief "Make the AI engineering visible". No new experiment, model call, rule change or deployment.

**Structure.** 20 main slides (was 19) and 30 appendix slides, with the divider (was 28).

- `flow`, `agent`, `evidence` (new) and `assess` replace the three AI slides. `flow` shows the three AI stages and the code between them. `agent` shows the Strands loop, its context and its controls. `evidence` shows why extraction is a separate call. `assess` shows the input, the seven labels, the real output and the rule result.
- `production` and `state-machine` show the three AI stages apart. Activity after signup has its own workflow with rules only (ADR-029).
- New appendix slides: `execution` (calls, tokens and limits of the Attio run) and `prompt-research` (the research and extraction prompts, and the extraction schema).
- `research-trace` has no text that `evidence` repeats.

**Facts found in this revision.**

| Fact | Source |
|---|---|
| "190+ team members." starts at character 547 of the Attio careers page. The agent preview ends at character 300 | The local raw page `S9.txt` (not in the repository), `SNIPPET_CHARS` in `tools.py` |
| The first LinkedIn page that the agent opened does not have the range "51-200". The trace stores no search previews, so the slide does not say where the agent saw it | The local raw page `S8.txt`, `research_trace.json` |
| Code removed 15 values in the Attio run, and 4 items with an unclear company did not go to the assessment | `extraction.json`, `evidence.json` |
| The run does not store the number of agent turns, retries or the cost | `manifest.json` |

`build.py` also stops when the Attio figures or the prompt quotes do not agree with the stored files.

## 2026-12-12: simpler slides and the post-signup rules

Source: the revision brief "Deck simplification and post-signup revision". No new experiment, model call, rule change or deployment.

**Structure.** 19 main slides (was 18) and 28 appendix slides, with the divider (was 24).

- New main slide `reassess`: the inputs, the order of the rules, the limits and the approval after signup. `signup` shows the same rules on Greyparrot and Metaview.
- New main slide `reliability`: four failures and the recovery from each. The old `workflow` diagram is now `state-machine` in the appendix.
- New appendix slides: `tavily` (what Tavily offers, and what applies here), `contract` (the Pydantic schema and all labels) and `signup-rules` (the exact reassessment rules and the known gaps).
- `results` has one visual. The 13 calls and the 30 provisional decisions are in `workload`.
- `agent`, `assess`, `evaluation`, `golden`, `feedback` and `next` have less text and one message each.

**Moved to the appendix.** The 97% quote match, 43 of 43 and 40 of 43 (`method`, `component-evals`), and the Python classes (`contract`).

**Links.** `build.py` now links each `{{L:...}}` to the public repository. Its history has other commit IDs, so `method` shows `79f33fd` in place of `fc175c2`.

**Facts found in this revision.**

| Fact | Source |
|---|---|
| A verified GBV can change a tier only if the signup evidence is "sufficient". None of the 43 has this label, so today the rule gives an investigation | `reassessment.py`, the stored `openai_assessment.json` files |
| The annual rate has no minimum period in the code. The policy file only has a note about a "sustained window" | `reassessment.py`, `routing_policy.yaml` |
| Tavily advertises filters for prompt injection, PII and malicious sources. Its API reference has no setting for them, and they were not tested | tavily.com and docs.tavily.com, read on 12 December 2026 |

`build.py` also stops when the reassessment limits in the policy do not agree with the slides.

## 2026-12-12: clarity and AI architecture

Source: the revision brief "Make the technical story clear to a first-time reader". No new experiment, model call, rule change or deployment.

**Structure.** 18 main slides (was 15) and 24 appendix slides, with the divider (was 21).

- New main slides: `agent` (how the Strands agent researches a company, with two real searches from the Attio run), `assess` (the seven fixed questions, the real prompt, the real answer and the rule result for Quantum Motion) and `close` (where each file is).
- New appendix slides: `research-trace` (each search of the Attio run), `method` (the evaluation method and its limits) and `component-evals` (a test for each component).
- `results`, `flow`, `process`, `improvements`, `evaluation` and `next` use business language. Versions, run IDs and rule IDs are in footnotes or in the appendix.
- `production` shows three flows with a legend, and a band with guardrails, traceability, observability, evaluation and access. `workflow` shows an event status with an expiry time in place of "Claim".
- `feedback` has text from the real Attio report and its evidence in place of the screenshot, and one feedback loop.

**Changed claims.**

| Before | Now | Reason |
|---|---|---|
| The report said "Move the company up to Tier 2" | "Review the proposed Tier 2 upgrade." | The system proposes and a person approves (`src/navan_growth/brief.py`) |
| The report said "growth or of much travel" for each company | It names only the sign that the labels have, and it says when travel intensity is unknown | Attio has no travel evidence |
| "policy 1.8" | "rules version 1.8" | Plain language |
| 552 tests | 553 tests | One new test for the report text |

**Open at that time.** The repository had no public address, so the file references were text.

## 2026-12-12: production architecture, golden set and sales feedback

No new experiment, model call, policy change or deployment. All new slides about AWS, the golden set and the pilot are marked as proposed.

**Structure.** 15 main slides (was 13) and 21 appendix slides, with the divider (was 18).

- `production`: a real AWS diagram with official icons (July 2026 package, `deck/icons/`). It replaces three rows of text.
- New main slides: `workflow` (the state machine and its failure paths), `golden` (how to measure accuracy), `feedback` (the sales loop, with a screenshot of the real Attio report, `deck/img/`).
- New appendix slides: `eval-design`, `pilot`, `aws-why`. `accuracy` and `controls` are rewritten.
- `roadmap` is joined with `next`. Its details are in `roadmap-more`.

**Corrections.**

| Slide | Change |
|---|---|
| `problem` | Tier 2 is $100K to under $500K, or 150+ employees, unless Tier 1 applies |
| `results` | The 12 are 3 upgrades, 2 tier reviews and 7 Tier 3 calls. The other 31 include 6 calls in Tier 2 |
| `attio` | The $47K annual GBV is on the slide |
| `quantum` | The real prompt (short form), the real labels and rule R06 |
| `improvements` | Says which results are two live runs and which is a replay on the same evidence |
| `flow`, `evaluation`, `models` | OpenAI gives labels and rules decide. Larger text in the diagram |
| `feedback` | A sales approval is not a label any more. The old `production` slide said that it was |

## 2026-12-12: revision from the final presentation brief

No new experiment, model call or policy change. All figures come from stored runs.

**Structure.** 13 main slides (was 12), an appendix divider and 17 appendix slides.

- New: `process` (28 development, 15 evaluation prospects), `improvements` (three before/after examples), `roadmap`, `appendix`, `devlog`, `roadmap-more`.
- Healf moved from the main deck to the appendix (`healf`, which now includes `healf-fix`). The results slide says that the upgrade is disputed. Healf stays in all counts.
- `flow` is now a real diagram with the Jev branch, the baseline path and the approval flag.
- `evaluation` shows the agreement between the two models as bars. `prompt` is removed: `prompt-full` and `models` hold its content.

**Changed claims.**

| Before | Now | Reason |
|---|---|---|
| "About 12 new tasks" | 12 candidate interventions: 5 tier reviews and 7 Tier 3 calls | The data does not show what Sales does today |
| "Test prospects" | Evaluation prospects, partially independent | Attio had three early runs. All rows were seen before the split |
| "Yearly bookings" (dollars) | Annual GBV | "Bookings" now means only a number of trips |
| Repeat test on the main slide | Appendix only, marked as policy 1.5 | It was not repeated with policy 1.8 |

**Evidence for the before/after examples** (all development prospects).

| Example | Before | After | Change |
|---|---|---|---|
| Quantum Motion, roles counted | 0, run `20261212T101219Z` | 11, run `20261212T110854Z` | ADR-025, commit `8139cb7` |
| IMU Biosciences, roles counted | 4, run `20261212T101219Z` | 2, run `20261212T110854Z` | ADR-025. The old and the new code on each stored bundle also give 4 and 2 |
| Bionical, tier action | upgrade, run `20261211T224146Z` | review, run `20261211T230133Z` | ADR-020, policy 1.6, same evidence bundle |

`build.py` now stops when the main figures in the slides do not agree with the stored results (`check_figures`).
