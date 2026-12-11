"""The model behind every Strands agent: research, extraction and the classifier (ADR-016).

MODEL_PROVIDER in .env selects OpenAI or Bedrock. The imports are inside the function, so the offline
tests need no `research` extra.
"""

import os
from typing import Any

from navan_growth.domain.enums import Provider

REASONING_TOKENS = 8000
MODEL_ENV = {Provider.OPENAI: "OPENAI_MODEL_ID", Provider.BEDROCK: "BEDROCK_MODEL_ID"}


def model_provider() -> Provider:
    """The provider of research, extraction and the authoritative classifier in shadow mode. ValueError if not a model."""
    provider = Provider(os.environ.get("MODEL_PROVIDER", "openai").strip())
    if provider not in MODEL_ENV:
        raise ValueError(f"MODEL_PROVIDER must be one of {sorted(MODEL_ENV)}, not {provider}")
    return provider


def model_id(provider: Provider) -> str | None:
    return os.environ.get(MODEL_ENV[provider], "").strip() or None  # Spaces only: missing.


def strands_model(provider: Provider, model: str, timeout_s: float, max_tokens: int,
                  reasoning_effort: str | None = None, parallel_tools: bool = True) -> Any:
    """`reasoning_effort` (OpenAI only): use the Responses API, where a reasoning model keeps reasoning with tools.
    Without it, Chat Completions with reasoning off (research and extraction: their token budgets assume no reasoning)."""
    if provider == Provider.OPENAI:
        client_args = {"api_key": os.environ["OPENAI_API_KEY"], "timeout": timeout_s, "max_retries": 2}
        if reasoning_effort:
            from strands.models.openai_responses import OpenAIResponsesModel
            # Reasoning tokens count in max_output_tokens, so the answer keeps its own max_tokens on top.
            return OpenAIResponsesModel(client_args=client_args, model_id=model, params={
                "max_output_tokens": max_tokens + REASONING_TOKENS, "reasoning": {"effort": reasoning_effort}})
        from strands.models.openai import OpenAIModel
        params = {"max_completion_tokens": max_tokens, "temperature": 0, "reasoning_effort": "none"}
        if not parallel_tools:  # ADR-018: one message with about 206 web_search calls hit max_tokens (P-019).
            params["parallel_tool_calls"] = False
        return OpenAIModel(client_args=client_args, model_id=model, params=params)
    # shortcut: Bedrock has no parallel_tool_calls switch here; the session caps still bound the searches.
    from botocore.config import Config
    from strands.models import BedrockModel
    config = Config(read_timeout=timeout_s, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"})
    return BedrockModel(model_id=model, region_name=os.environ.get("AWS_REGION", "us-east-1"),
                        boto_client_config=config, temperature=0, max_tokens=max_tokens)
