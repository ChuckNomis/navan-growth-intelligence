"""The bounded Strands research agent (ADR-007). Two read-only tools; the session enforces the caps."""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from navan_growth.classification.interface import error_status, load_prompt, run_with_deadline
from navan_growth.domain.enums import StageStatus
from navan_growth.domain.schemas import NormalizedLead, Usage
from navan_growth.research.tools import ResearchSession

PROMPT = Path(__file__).resolve().parents[3] / "prompts" / "research.md"
DEADLINE_S = 240  # ADR-007, ADR-013. Pages retrieved before the deadline stay in the session.
# One turn is one model call plus its tool calls. 10 searches and the agent's extracts fit in 24 turns.
LIMITS = {"turns": 24, "total_tokens": 120_000}


@dataclass
class ResearchOutcome:
    session: ResearchSession
    status: StageStatus
    summary: str | None
    prompt_version: str
    usage: Usage = field(default_factory=Usage)
    warnings: list[str] = field(default_factory=list)


def strands_research_agent(model_id: str, region: str) -> Callable[[str, ResearchSession], Any]:
    """Build the agent factory. The import is here, so the offline tests need no `research` extra."""
    from botocore.config import Config
    from strands import Agent, tool
    from strands.models import BedrockModel
    from strands.tools.executors import SequentialToolExecutor

    config = Config(read_timeout=60, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"})

    def make(system_prompt: str, session: ResearchSession):
        @tool
        def web_search(query: str) -> str:
            """Search the public web for company-level information. Returns titles, URLs and short snippets."""
            return json.dumps(session.search(query))

        @tool
        def web_extract(urls: list[str]) -> str:
            """Retrieve the text of public pages. Returns a source ID and a short snippet for each URL."""
            return json.dumps(session.extract(urls))

        model = BedrockModel(model_id=model_id, region_name=region, boto_client_config=config,
                             temperature=0, max_tokens=2000)
        # Sequential: the default concurrent executor could run two extracts at once (the session lock also guards it).
        return Agent(model=model, system_prompt=system_prompt, tools=[web_search, web_extract],
                     tool_executor=SequentialToolExecutor(), callback_handler=None)
    return make


def tavily_client() -> Any:
    from tavily import TavilyClient
    return TavilyClient(api_key=os.environ["TAVILY_API_KEY"])  # KeyError: blocked, see run_research.


def run_research(lead: NormalizedLead, session: ResearchSession,
                 agent_factory: Callable[[str, ResearchSession], Any]) -> ResearchOutcome:
    """Run the agent once. It never raises: a failure is a status, and the pages already retrieved stay."""
    version, system = load_prompt(PROMPT)
    seeded = session.seed()  # Code, not the agent, retrieves the official pages (ADR-013).
    if session.blocked_reason:  # A credential or quota error: no model call.
        session.close()
        return ResearchOutcome(session, StageStatus.FAILED, None, version, warnings=[f"research blocked: {session.blocked_reason}"])
    pages = "\n".join(f"- {r.get('source_id', '-')} {r['url']} ({r['status']})" for r in seeded) or "- none"
    task = (f"Company: {lead.lead.company_name}\nDomain: {lead.canonical_domain}\n"
            f"Official pages that the code already extracted (do not extract them again):\n{pages}\n"
            "Research this company within the tool budget, then write the research summary.")
    try:
        agent = agent_factory(system, session)
        result = run_with_deadline(lambda: agent.invoke_async(task, limits=LIMITS), DEADLINE_S)
    except Exception as error:
        session.fill()  # ADR-015: the search results already found still give pages.
        session.close()  # A tool thread that still runs after the deadline records nothing more.
        status = error_status(error).value
        return ResearchOutcome(session, StageStatus.DEGRADED if session.contents else StageStatus.FAILED, None,
                               version, warnings=[f"research agent {status}: {type(error).__name__}: {error}"])
    session.fill()  # ADR-015: code extracts the search results that the agent did not extract.
    session.close()
    tokens = result.metrics.accumulated_usage
    usage = Usage(input_tokens=tokens.get("inputTokens"), output_tokens=tokens.get("outputTokens"))
    warnings = [f"agent stopped: {result.stop_reason}"] if str(result.stop_reason).startswith("limit_") else []
    status = StageStatus.OK if session.contents and not warnings else (
        StageStatus.DEGRADED if session.contents else StageStatus.FAILED)
    return ResearchOutcome(session, status, str(result).strip() or None, version, usage, warnings)
