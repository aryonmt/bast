"""Versioned integrity marker for a stage 6 analysis handoff."""

from pydantic import BaseModel, ConfigDict


class AnalysisManifest(BaseModel):
    """Identity and byte digests of a fully written analysis package."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: str = "1.0"
    run_id: str
    document_hash: str
    snapshot_id: str
    complete: bool
    files: dict[str, str]
