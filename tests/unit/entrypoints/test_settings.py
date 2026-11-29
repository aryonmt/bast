"""Unit tests for ``Settings`` and the ``.env.example`` file that documents it."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from bast_agent.entrypoints.settings import Settings

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_defaults_when_nothing_is_set():
    settings = Settings()
    assert settings.runs_root == Path("runs")
    assert settings.max_document_bytes == 2_000_000
    assert settings.max_block_bytes == 6_000


def test_environment_overrides_defaults(monkeypatch):
    monkeypatch.setenv("BAST_MAX_DOCUMENT_BYTES", "2048")
    assert Settings().max_document_bytes == 2048


def test_unknown_key_in_dotenv_is_an_error(tmp_path):
    (tmp_path / ".env").write_text("BAST_TYPO_FIELD=1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        Settings()


def test_env_example_lists_exactly_the_settings_fields():
    documented = {
        line.split("=", 1)[0].removeprefix("BAST_").lower()
        for line in (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if line.startswith("BAST_")
    }
    assert documented == set(Settings.model_fields)


def test_gateway_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("BAST_GATEWAY_BASE_URL", "https://arionhub.pro/v1")
    monkeypatch.setenv("BAST_GATEWAY_API_KEY", "sk-from-env")
    monkeypatch.setenv("BAST_MODEL_A", "gpt-5.6-luna")
    monkeypatch.setenv("BAST_MODEL_B", "claude-haiku-5-5")

    settings = Settings()

    assert settings.gateway_base_url == "https://arionhub.pro/v1"
    assert settings.gateway_api_key is not None
    assert settings.gateway_api_key.get_secret_value() == "sk-from-env"
    assert settings.model_a == "gpt-5.6-luna"
    assert settings.model_b == "claude-haiku-5-5"


def test_gateway_key_is_redacted_from_secret_values(monkeypatch):
    monkeypatch.setenv("BAST_GATEWAY_API_KEY", "sk-secret-value")
    assert "sk-secret-value" in Settings().secret_values()
