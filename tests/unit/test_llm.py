import pytest

from navan_growth.domain.enums import Provider
from navan_growth.llm import REASONING_TOKENS, strands_model


def test_openai_reasons_only_on_the_responses_api(monkeypatch):
    pytest.importorskip("strands.models.openai_responses")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    reasoning = strands_model(Provider.OPENAI, "m", 60, 2000, reasoning_effort="low")
    assert type(reasoning).__name__ == "OpenAIResponsesModel"
    assert reasoning.config["params"] == {"max_output_tokens": 2000 + REASONING_TOKENS, "reasoning": {"effort": "low"}}
    plain = strands_model(Provider.OPENAI, "m", 30, 2000)
    assert type(plain).__name__ == "OpenAIModel" and plain.config["params"]["reasoning_effort"] == "none"


def test_the_research_model_makes_one_tool_call_at_a_time(monkeypatch):  # ADR-018 (P-019)
    pytest.importorskip("strands.models.openai")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    assert strands_model(Provider.OPENAI, "m", 30, 4000, parallel_tools=False).config["params"]["parallel_tool_calls"] is False
    assert "parallel_tool_calls" not in strands_model(Provider.OPENAI, "m", 30, 4000).config["params"]
