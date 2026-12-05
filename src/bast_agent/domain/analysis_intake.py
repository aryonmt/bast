"""Immutable inventory of stage 1 and stage 2 input occurrences."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from bast_agent.domain.structural_model import OverrideOutcome


class IntakeBlock(BaseModel):
    """One source block, awaiting semantic review."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    block_id: str
    kind: str
    candidate_ids: tuple[str, ...] = ()
    coverage_hint_ids: tuple[str, ...] = ()
    review_status: str = "pending"


class IntakeCandidate(BaseModel):
    """One occurrence in the immutable stage 2 artifact."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    kind: str
    position: int
    local_id: str | None = None
    source_blocks: tuple[str, ...] = ()
    unknown_blocks: tuple[str, ...] = ()
    quarantined: bool = False
    diagnostics: tuple[str, ...] = ()


class OverrideDirective(BaseModel):
    """Applied human action with lineage to immutable candidate occurrences."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    index: int
    action: Literal["add", "replace", "disable"]
    target_id: str | None = None
    replacement_id: str | None = None
    source_pointer: str | None = None


class AnalysisIntake(BaseModel):
    """Input identity and occurrence ledgers for later review."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: str = "1.0"
    run_id: str
    document_hash: str
    inputs: dict[str, str]
    blocks: tuple[IntakeBlock, ...]
    candidates: tuple[IntakeCandidate, ...]
    override_digest: str | None = None
    override_outcomes: tuple[OverrideOutcome, ...] = ()
    override_directives: tuple[OverrideDirective, ...] = ()
