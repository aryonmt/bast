"""``Settings``: the single, typed view of the configuration and the only environment reader.

Every variable has the ``BAST_`` prefix and the upper-cased field name (for example
``BAST_RUNS_ROOT``). Unknown ``BAST_*`` keys in a ``.env`` file are an error
(``extra="forbid"``) so typos cannot silently do nothing. ``.env.example`` lists every field.

Nothing else in ``src`` may read ``os.environ``/``os.getenv`` (architecture test).
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_RETIRED_PROVIDER_VARIABLES = frozenset(
    {
        "bast_gateway_api_key",
        "bast_gateway_base_url",
        "bast_model_a",
        "bast_model_b",
        "bast_nvidia_api_key",
        "bast_nvidia_model",
    }
)


def environment_snapshot() -> Mapping[str, str]:
    """Return the process environment (the only place outside this module that may read it).

    Returns:
        A read-only view of the current environment variables.
    """
    return os.environ


class Settings(BaseSettings):
    """Application configuration loaded from the environment and an optional ``.env``.

    Attributes:
        runs_root: Folder holding one sub-folder per run.
        max_document_bytes: Largest accepted document, in UTF-8 bytes.
        max_block_bytes: Blocks above this size are flagged as oversized (never cut).
        gemini_api_key: Key of the Gemini API. Never written to a run folder.
        gemini_api_key_2: Optional second Gemini key for the shared request pool.
        gemini_api_key_3: Optional third Gemini key, used the same way as the second.
        gemini_model: Gemini model name used for extraction and review.
        gemini_review_model: Optional Gemini model override for Stage 4 semantic review.
        service_token: Bearer token required by the REST API. Empty refuses to start the API.
        target_allowlist: Comma-separated ``host:port`` entries (or ``http://host:port``) of
            test systems the API may run against. Empty refuses every target.
        password_env_prefix: Required prefix of the environment variables that hold test
            account passwords.
        target_token_env_prefix: Required prefix of the environment variables that hold the
            bearer token a run's probes send to the test system.
    """

    model_config = SettingsConfigDict(
        env_prefix="BAST_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
    )

    runs_root: Path = Path("runs")
    max_document_bytes: int = Field(default=2_000_000, gt=0)
    max_block_bytes: int = Field(default=6_000, gt=0)
    gemini_api_key: SecretStr | None = None
    gemini_api_key_2: SecretStr | None = None
    gemini_api_key_3: SecretStr | None = None
    gemini_api_key_4: SecretStr | None = None
    gemini_api_key_5: SecretStr | None = None
    gemini_api_key_6: SecretStr | None = None
    gemini_api_key_7: SecretStr | None = None
    gemini_api_key_8: SecretStr | None = None
    gemini_api_key_9: SecretStr | None = None
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_review_model: str | None = None
    service_token: SecretStr = SecretStr("")
    target_allowlist: Annotated[list[str], NoDecode] = Field(default_factory=list)
    password_env_prefix: str = "BAST_PW_"  # noqa: S105 - env var name prefix, not a credential
    target_token_env_prefix: str = "BAST_TARGET_TOKEN_"  # noqa: S105 - env var name prefix

    @model_validator(mode="before")
    @classmethod
    def _discard_retired_provider_variables(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        return {key: value for key, value in data.items() if key not in _RETIRED_PROVIDER_VARIABLES}

    @field_validator("gemini_review_model", mode="before")
    @classmethod
    def _empty_review_model_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("target_allowlist", mode="before")
    @classmethod
    def _split_allowlist(cls, value: object) -> object:
        """Split the comma-separated environment form into a list of entries."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    def secret_values(self) -> list[str]:
        """Return the plain value of every configured secret, for the redactor only.

        Returns:
            The API keys and the service token that are set. Never log or print them.
        """
        keys = (
            self.gemini_api_key,
            self.gemini_api_key_2,
            self.gemini_api_key_3,
            self.gemini_api_key_4,
            self.gemini_api_key_5,
            self.gemini_api_key_6,
            self.gemini_api_key_7,
            self.gemini_api_key_8,
            self.gemini_api_key_9,
            self.service_token,
        )
        return [
            key.get_secret_value() for key in keys if key is not None and key.get_secret_value()
        ]
