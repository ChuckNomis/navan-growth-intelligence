# How the research agent and the LLM calls work

This page explains the AI steps between a signup and a recommendation. The example is the stored [Attio run](../../../artifacts/20261212T113430Z/P-002/).

**In one sentence:** an agent finds the pages, a separate LLM call copies facts from each page, code checks each fact, and a last LLM call assesses the facts. No LLM selects the tier.

## The full flow

```mermaid
flowchart TD
  A[Signup: company and domain] --> B[Code: fixed searches and pages]
  B --> C[Strands agent: chooses searches and pages]
  C --> D[Code: fill step, if page budget remains]
  D --> E[LLM extraction: one call for each page]
  E --> F[Code: checks each fact, then freezes the evidence]
  F --> G[LLM assessment: seven fixed questions]
  G --> H[Code: rules select the tier and the next action]
```

| LLM step | Calls for each company | Tools | Input | Output |
|---|---|---|---|---|
| **Research agent** | One loop, up to 24 turns | Search and extract | Goals, company, results so far | Stored pages and a summary |
| **Extraction** | One for each page | None | One full page | Facts with literal quotes |
| **Assessment** | One | None | The checked facts | Seven labels with evidence IDs |

An extraction or assessment call can make one more attempt if its answer does not fit the schema.

## 1. Code gets the obvious pages first

Before the agent starts, fixed code gets:

- the home page and some official pages (about, careers, locations, press)
- the job board of the company
- the first result of a search for the number of employees on the official site

Each company thus gets the same start. This step can use some of the search and page budget.

## 2. The Strands agent

An agent is an LLM in a loop with tools. [Strands](https://strandsagents.com/) is the framework that runs the loop. This agent has two tools, and both only read:

- `web_search(query)`: returns up to 5 results, with URLs, titles and short snippets.
- `web_extract(urls)`: gets the page text through Tavily.

### How the agent knows what to look for

The prompt gives the goals. It does not give a fixed list of searches. The agent writes each search from three inputs:

| Input | What it gives |
|---|---|
| System prompt, [prompts/research.md](../../../prompts/research.md) | What to look for, and the source rules. It is the same for each company. |
| Task message | The company, the domain and the pages that code already has |
| Tool results | What the last search or page showed |

The goals in the prompt are identity, headcount, locations, travel requirements, growth and support complexity.

### What happens in the loop

An LLM has no memory between calls. In each turn, Strands sends the full conversation again, with the newest result at the end. The LLM answers with a tool request or with the final text.

```mermaid
flowchart TD
  A[Prompt and task] --> B[LLM reads the full conversation]
  B --> C{What does it answer?}
  C -->|a tool request| D[Our code runs the search or the extract]
  D --> E[The result goes into the conversation]
  E --> B
  C -->|text only| F[Summary: the loop ends]
```

No code says "now search for funding". The LLM compares the goals with the results and chooses the next step.

### One turn in detail

```mermaid
sequenceDiagram
  participant L as Agent LLM
  participant C as Our code
  participant T as Tavily
  L->>C: web_search(query)
  C->>T: search, if budget remains
  T-->>C: up to 5 results
  C-->>L: URLs, titles, 300-character snippets
  L->>C: web_extract(urls)
  C->>T: extract, if the URL is permitted
  T-->>C: page text
  Note over C: Code stores up to 20,000 characters
  C-->>L: source ID and first 300 characters
```

The agent sees only the first 300 characters of a page. The longer stored text goes to the extraction step.

### What the agent decides, and what code decides

- **The agent decides** the search words, the pages to open and when to stop.
- **Code decides** which URLs are permitted. It refuses addresses without HTTPS, private addresses and personal LinkedIn profiles.
- **Code sets the limits** for each company: 10 searches, 14 pages, 24 turns, 120,000 tokens and 240 seconds. The fixed steps use the same search and page budget.

The written summary of the agent is not evidence. Only the stored pages go to the next step.

### The Attio run

Code made 2 searches and got 7 pages. Then the agent made 4 searches and got 7 more pages:

| Goal | Search by the agent | Pages that it opened |
|---|---|---|
| LinkedIn page | "Attio LinkedIn company page company size locations" | LinkedIn page |
| Offices and hiring | "site:attio.com Attio team employees office London New York hiring 2025" | Careers page and 3 job pages |
| Growth | "Attio funding Series B 2025 official press release office New York San Francisco" | Press release |
| Headcount | "Attio employees headcount LinkedIn 51-200 2025 company size" | Second copy of the LinkedIn page |

The last search contains "51-200", the LinkedIn size range. The prompt and the task do not contain it, so this shows an adaptive search. The run does not store the search snippets or the reasons of the agent, so the "Goal" column is an interpretation.

After the agent stops, code extracts useful search results that the agent did not open. In this run the page budget was used, so the fill step added nothing.

## 3. The extraction call

For each stored page, code sends the company name, the domain and the page text to an LLM. The prompt is [prompts/evidence_extraction.md](../../../prompts/evidence_extraction.md). The LLM has no search tool. It returns a list of facts in a fixed Pydantic schema.

This is one of the 36 facts from the Attio careers page, with the field names of the schema:

```json
{
  "source_id": "S9",
  "evidence_type": "headcount",
  "observation": "Attio reports 190+ team members.",
  "supporting_excerpt": "190+ team members.",
  "value": {"low": 190, "high": 190, "unit": "employees"},
  "scope": "entity"
}
```

### Why this is a separate call

- **Different question.** The agent asks "Where do I look next?". The extraction asks "What does this page say?".
- **Smaller context.** The agent sends its full conversation in each turn. Full pages in that conversation would use many more tokens.
- **Better proof.** Code cannot check a free summary well. It can compare a literal quote with the page.
- **Easier correction.** If a fact is missing, we can see which step failed: the search or the extraction.

In the Attio run, the summary of the agent says "No reliable exact headcount". The extraction found "190+ team members" on the careers page that the agent opened. The sentence starts at character 547 of that page, and the preview of the agent ends at character 300.

## 4. Code checks each fact

| Check | If it fails |
|---|---|
| Is the quote in the stored page text? | The fact is marked as a mismatch and is not used |
| Is the number in the quote? For a headcount, is it next to a word such as "employees"? | The number is removed |
| Does a page outside the company's domain name the company? | The scope becomes "unknown", except for a matching LinkedIn page or job board |

Code also adds the URL, the dates and the source reliability. The LLM does not write them. Then code freezes the evidence with a SHA-256 hash.

In the Attio run, all 104 quotes were on their pages. This check proves that the page contains the quote. It does not prove that the page is true.

## 5. The assessment call

One more LLM call reads the checked facts and answers seven fixed questions, for example growth, travel intensity and support complexity. The prompt is [prompts/classification.md](../../../prompts/classification.md), and the questions are in [rubrics/](../../../rubrics/).

- Each answer has a label from a fixed list. "Unknown" or "insufficient" is a permitted answer when evidence is missing.
- Each cited evidence ID must exist in the frozen evidence.
- The input does not contain the supplied tier or the activity after signup.
- If the answer stays invalid, the baseline tier stays.

For Attio, growth was "growing" and travel intensity was "unknown".

TypeSafe Jev can answer the same questions from the same evidence. This is for comparison only and has no effect on the decision.

## 6. Rules make the recommendation

The rules in [policies/routing_policy.yaml](../../../policies/routing_policy.yaml) select the tier and the next action. For Attio, two facts show 150 or more employees:

- "close to 200 people in the team", on the blog. The fixed search found this page, and the rule used this fact.
- "190+ team members", on the careers page. The agent found this page, and it gives the same result.

The system proposed Tier 2. A person must approve the change.

## Where to find the code

| Step | File |
|---|---|
| Agent, limits and tools for the LLM | [agent.py](agent.py) |
| Tavily calls, fixed steps, budgets and URL checks | [tools.py](tools.py) |
| Extraction, quote check and frozen evidence | [extraction.py](extraction.py) |
| Number and freshness checks | [validation.py](validation.py) |
| Assessment call | [../classification/model.py](../classification/model.py) |
| Rules | [../routing/decision_engine.py](../routing/decision_engine.py) |

All LLM steps in the Attio run used `gpt-6-luna`. Its `manifest.json` records the models and the prompt versions.
