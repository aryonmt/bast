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


def test_only_gemini_is_configurable_as_a_language_model_provider():
    fields = Settings.model_fields
    assert "gemini_model" in fields
    assert all(not name.startswith(("nvidia_", "gateway_", "model_")) for name in fields)


def test_legacy_provider_variables_cannot_prevent_gemini_from_loading(tmp_path):
    legacy = tmp_path / "legacy-settings.env"
    legacy.write_text(
        "BAST_GEMINI_API_KEY=fake-key\nBAST_NVIDIA_API_KEY=retired-key\n"
        "BAST_GATEWAY_BASE_URL=https://example.test\nBAST_MODEL_A=retired-model\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=legacy)

    assert settings.secret_values() == ["fake-key"]


def test_additional_gemini_key_is_included_in_secret_values(monkeypatch):
    monkeypatch.setenv("BAST_GEMINI_API_KEY_2", "sk-secret-value")
    assert "sk-secret-value" in Settings().secret_values()
