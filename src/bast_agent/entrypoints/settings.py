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

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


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
        gemini_api_key: Key of the Google Gemini API (Model A). Never written to a run folder.
        gemini_api_key_2: Optional second Gemini key (another account); Model A alternates between
            the keys to stay under the rate limit.
        gemini_api_key_3: Optional third Gemini key, used the same way as the second.
        gemini_model: Gemini model name used for Model A.
        nvidia_model: NVIDIA model id used for Model B.
        nvidia_api_key: Key of the NVIDIA API (Model B). Never written to a run folder.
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
    gemini_model: str = "gemini-3.5-flash-lite"
    nvidia_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    nvidia_api_key: SecretStr | None = None
    gateway_base_url: str | None = None
    gateway_api_key: SecretStr | None = None
    model_a: str = "gpt-5.6-luna"
    model_b: str = "claude-haiku-5-5"
    service_token: SecretStr = SecretStr("")
    target_allowlist: Annotated[list[str], NoDecode] = Field(default_factory=list)
    password_env_prefix: str = "BAST_PW_"  # noqa: S105 - env var name prefix, not a credential
    target_token_env_prefix: str = "BAST_TARGET_TOKEN_"  # noqa: S105 - env var name prefix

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
            self.nvidia_api_key,
            self.gateway_api_key,
            self.service_token,
        )
        return [
            key.get_secret_value() for key in keys if key is not None and key.get_secret_value()
        ]
