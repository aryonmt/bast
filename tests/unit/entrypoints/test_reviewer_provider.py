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
    made: list[GeminiProvider] = []

    def record(settings: Settings, api_key: str) -> GeminiProvider:
        provider = GeminiProvider(api_key=api_key, model=settings.gemini_model)
        made.append(provider)
        return provider

    monkeypatch.setattr(bootstrap, "_gemini_provider", record)
    settings = Settings(
        _env_file=None,
        gemini_api_key=SecretStr("fake-key"),
    )

    def check_providers(**kwargs):
        assert kwargs["reviewer"] is kwargs["llm"]
        return build_default_stages(**kwargs)

    monkeypatch.setattr(bootstrap, "build_default_stages", check_providers)
    bootstrap.build_runner(bootstrap.build_runtime(settings))
    assert len(made) == 1
    assert isinstance(made[0], GeminiProvider)
