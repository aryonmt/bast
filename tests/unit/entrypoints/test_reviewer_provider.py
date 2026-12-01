"""The reviewer uses Gemini even when the extractor has a gateway configured."""

import pytest
from pydantic import SecretStr

from bast_agent.adapters.llm.gemini import GeminiProvider
from bast_agent.entrypoints import bootstrap
from bast_agent.entrypoints.settings import Settings

pytestmark = pytest.mark.unit


def test_reviewer_is_gemini_when_gateway_and_nvidia_are_configured(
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
        nvidia_api_key=SecretStr("fake-nvidia"),
        gateway_base_url="https://example.test",
        gateway_api_key=SecretStr("fake"),
    )
    bootstrap._reviewer_provider(settings)
    assert len(made) == 1
    assert isinstance(made[0], GeminiProvider)
