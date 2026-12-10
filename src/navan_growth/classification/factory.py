"""Choose the classifiers from the provider mode (ADR-008 item 5)."""

import os

from navan_growth.classification.bedrock import BedrockClassifier
from navan_growth.classification.interface import Classifier
from navan_growth.classification.jev import JevClassifier
from navan_growth.domain.enums import ProviderMode


def classifiers(mode: ProviderMode) -> tuple[Classifier, Classifier | None]:
    """Return (authoritative, shadow). Only the authoritative result reaches the policy engine.

    Model IDs come from the environment (`.env.example`), not from code.
    """
    def bedrock() -> Classifier:
        model_id = os.environ.get("BEDROCK_MODEL_ID")
        if not model_id:
            raise ValueError("set BEDROCK_MODEL_ID")
        return BedrockClassifier(model_id, os.environ.get("AWS_REGION", "us-east-1"))

    def jev() -> Classifier:
        return JevClassifier(os.environ.get("JEV_MODEL_ID", "jev-latest"))

    return {
        ProviderMode.BEDROCK: lambda: (bedrock(), None),
        ProviderMode.JEV: lambda: (jev(), None),
        ProviderMode.SHADOW: lambda: (bedrock(), jev()),
    }[mode]()
