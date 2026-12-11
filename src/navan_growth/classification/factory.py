"""Choose the classifiers from the provider mode (ADR-008 item 5)."""

import os

from navan_growth.classification.interface import Classifier
from navan_growth.classification.jev import JevClassifier
from navan_growth.classification.model import ModelClassifier
from navan_growth.domain.enums import Provider, ProviderMode
from navan_growth.llm import MODEL_ENV, model_id, model_provider


def classifiers(mode: ProviderMode) -> tuple[Classifier, Classifier | None]:
    """Return (authoritative, shadow). Only the authoritative result reaches the policy engine.

    Model IDs come from the environment (`.env.example`), not from code.
    """
    def model(provider: Provider) -> Classifier:
        if not (name := model_id(provider)):
            raise ValueError(f"set {MODEL_ENV[provider]}")
        return ModelClassifier(provider, name)

    def jev() -> Classifier:
        return JevClassifier(os.environ.get("JEV_MODEL_ID", "jev-latest"))

    return {
        ProviderMode.BEDROCK: lambda: (model(Provider.BEDROCK), None),
        ProviderMode.OPENAI: lambda: (model(Provider.OPENAI), None),
        ProviderMode.JEV: lambda: (jev(), None),
        ProviderMode.SHADOW: lambda: (model(model_provider()), jev()),  # ADR-016: MODEL_PROVIDER is authoritative.
    }[mode]()
