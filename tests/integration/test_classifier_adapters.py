"""Opt-in: one live call to each classifier adapter (costs money). Run: pytest -m integration tests/integration

The input is the synthetic fixture bundle (example.com), not research about a real company.
Needs `pip install -e .[research]`, AWS credentials (AWS_PROFILE), BEDROCK_MODEL_ID and TYPESAFE_API_KEY.
"""

import json
import os
from pathlib import Path

import pytest

from navan_growth.classification.bedrock import BedrockClassifier
from navan_growth.classification.interface import load_rubrics, result_problems
from navan_growth.classification.jev import JevClassifier
from navan_growth.domain.enums import ClassificationStatus
from navan_growth.domain.schemas import EvidenceBundle, LeadSubmitEvent
from navan_growth.ingestion.entity_resolution import normalize

pytestmark = pytest.mark.integration  # The adapters set their own timeouts and Strands limits.
pytest.importorskip("strands")

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "synthetic"
RUBRICS = load_rubrics(ROOT / "rubrics")
BUNDLE = EvidenceBundle.model_validate_json((FIX / "evidence_bundle.json").read_text(encoding="utf-8"))
LEAD = normalize([LeadSubmitEvent.model_validate_json((FIX / "lead_submit_event.json").read_text(encoding="utf-8"))])[0]


@pytest.mark.parametrize("make", [
    lambda: BedrockClassifier(os.environ["BEDROCK_MODEL_ID"], os.environ.get("AWS_REGION", "us-east-1")),
    lambda: JevClassifier(os.environ.get("JEV_MODEL_ID", "jev-latest")),
], ids=["bedrock", "jev"])
def test_live_adapter(make):
    result = make().classify(LEAD, BUNDLE, RUBRICS)
    print(json.dumps(result.model_dump(mode="json")))
    assert result.status == ClassificationStatus.OK, result.warnings
    assert result_problems(result, LEAD, BUNDLE, RUBRICS) == []
