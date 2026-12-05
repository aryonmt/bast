"""Extraction and review share one Gemini key pool."""

import pytest
from pydantic import SecretStr

from bast_agent.adapters.llm.gemini import GeminiProvider
from bast_agent.entrypoints import bootstrap
from bast_agent.entrypoints.settings import Settings
from bast_agent.modules.default_stages import build_default_stages

pytestmark = pytest.mark.unit


def test_extraction_and_review_share_the_same_gemini_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    labels: list[str] = []

    def record(settings: Settings, api_key: str, *, key_label: str) -> GeminiProvider:
        labels.append(key_label)
        return GeminiProvider(api_key=api_key, model=settings.gemini_model)

    monkeypatch.setattr(bootstrap, "_gemini_provider", record)
    settings = Settings(
        _env_file=None,
        gemini_api_key_2=SecretStr("fake-key"),
        gemini_api_key_4=SecretStr("fake-key"),
        gemini_api_key_7=SecretStr("another-fake-key"),
    )

    def check_providers(**kwargs):
        assert kwargs["reviewer"] is kwargs["llm"]
        return build_default_stages(**kwargs)

    monkeypatch.setattr(bootstrap, "build_default_stages", check_providers)
    bootstrap.build_runner(bootstrap.build_runtime(settings))
    assert labels == ["BAST_GEMINI_API_KEY_2", "BAST_GEMINI_API_KEY_7"]
