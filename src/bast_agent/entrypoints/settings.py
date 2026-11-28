"""``Settings``: the single, typed view of the configuration and the only environment reader.

Every variable has the ``BAST_`` prefix and the upper-cased field name (for example
``BAST_RUNS_ROOT``). Unknown ``BAST_*`` keys in a ``.env`` file are an error
(``extra="forbid"``) so typos cannot silently do nothing. ``.env.example`` lists every field.

Nothing else in ``src`` may read ``os.environ``/``os.getenv`` (architecture test).
"""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from the environment and an optional ``.env``.

    Attributes:
        runs_root: Folder holding one sub-folder per run.
        max_document_bytes: Largest accepted document, in UTF-8 bytes.
        max_block_bytes: Blocks above this size are flagged as oversized (never cut).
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
