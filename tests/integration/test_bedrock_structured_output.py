"""Opt-in: one live Bedrock call (costs money). Run: pytest -m integration tests/integration

Checks MASTER_PLAN §7: can Bedrock return the `Assessments` contract through Strands structured
output? The input is the synthetic fixture bundle (example.com), not research about a real company.
Needs AWS credentials (AWS_PROFILE) and `pip install -e .[research]`.
"""

import json
import os
from pathlib import Path

import pytest

from navan_growth.domain.schemas import Assessments, EvidenceBundle

pytestmark = pytest.mark.integration
strands = pytest.importorskip("strands")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0")


def test_bedrock_returns_valid_assessments():
    from strands import Agent
    from strands.models import BedrockModel

    bundle = EvidenceBundle.model_validate_json((FIXTURES / "evidence_bundle.json").read_text(encoding="utf-8"))
    model = BedrockModel(model_id=MODEL_ID, region_name=os.environ.get("AWS_REGION", "us-east-1"), temperature=0, max_tokens=2000)
    agent = Agent(model=model, system_prompt="Answer each rubric field from the evidence only. Use unknown when the evidence is insufficient. Cite evidence IDs.", callback_handler=None)
    result = agent(
        "SYNTHETIC TEST DATA. Evidence bundle:\n" + bundle.model_dump_json(),
        structured_output_model=Assessments,
        # Without limits, a schema error makes Strands retry with a growing context (81 calls on 2026-12-10).
        limits={"turns": 3, "structured_output_attempts": 2, "total_tokens": 30000},
    )
    assert result.stop_reason not in ("limit_turns", "limit_total_tokens", "limit_structured_output_attempts"), result.stop_reason
    out = result.structured_output
    assert isinstance(out, Assessments)
    assert not bundle.unknown_ids(out.cited_ids())
    print(json.dumps({"model_id": MODEL_ID, "usage": result.metrics.accumulated_usage, "output": out.model_dump(mode="json")}))
