"""Artifact references, stage results and the run files (``status.json``, ``manifest.json``)."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, JsonValue


class ArtifactRef(BaseModel):
    """Pointer to one artifact stored in a run folder."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    sha256: str
    size_bytes: int


class StageOutcome(StrEnum):
    """How one stage ended inside a run."""

    OK = "ok"
    SKIPPED = "skipped"
    FAILED = "failed"


class StageResult(BaseModel):
    """What a stage returns: the artifacts it wrote and a small summary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: str
    artifacts: tuple[ArtifactRef, ...] = ()
    summary: dict[str, JsonValue] = {}

    def artifact_paths(self) -> list[str]:
        """Run-relative paths of the artifacts the stage wrote."""
        return [artifact.name for artifact in self.artifacts]


class RunState(StrEnum):
    """Lifecycle state of a run."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    ABORTED = "ABORTED"
    ERROR = "ERROR"


class RunStatus(BaseModel):
    """Content of ``status.json``: where a run is and how each stage ended."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    state: RunState
    stage: str | None
    started_at: datetime
    finished_at: datetime | None = None
    stage_outcomes: dict[str, StageOutcome] = {}
    error_code: str | None = None


class RequestRecord(BaseModel):
    """Content of ``request.json``: which document a run was asked to analyse.

    ``document_hash`` is the ``sha256:<hex>`` of the submitted UTF-8 text (``None`` only when
    the text cannot be encoded as UTF-8, in which case ingest fails).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    version: str
    document_hash: str | None


class RunConfig(BaseModel):
    """Configuration facts of a run that are recorded in its folder (no secrets).

    Attributes:
        code_version: Version of the installed ``bast-agent`` package.
        settings: Public settings of the run.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    code_version: str = "unknown"
    settings: dict[str, JsonValue] = {}


class RunManifest(RunConfig):
    """Content of ``manifest.json``: the run's configuration plus its identity."""

    run_id: str
    created_at: datetime
    stages: tuple[str, ...]
