"""Semantic claims, revisions and bounded repair proposals."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bast_agent.domain.document_review import EvidenceSpan, WindowAudit
from bast_agent.domain.policy import PolicyClaim, PolicyScope

SemanticStatus = Literal["supported", "provisional", "unsupported", "unreviewed"]


class SemanticClaim(BaseModel):
    """One revision of an assertion with source and candidate ancestry."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    claim_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    text: str = Field(min_length=1)
    kind: Literal["rule", "definition", "exception", "reference", "ambiguity", "other"] = "other"
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    semantic_status: SemanticStatus = "unreviewed"
    encoding_status: Literal["structured", "residual", "unresolved"] = "unresolved"
    candidate_ids: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    dissent: tuple[str, ...] = ()
    relevance: Literal["permission", "other", "unknown"] = "unknown"
    policy: PolicyClaim | None = None
    affected_scope: PolicyScope | None = None


class SemanticSnapshot(BaseModel):
    """A consistently identified active set of semantic claim revisions."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: str = Field(min_length=1)
    claims: tuple[SemanticClaim, ...] = ()


class SemanticPatch(BaseModel):
    """A proposed atomic change against a named snapshot and target revisions."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    action: Literal["add", "replace", "merge", "split", "references"]
    snapshot_id: str
    target_ids: tuple[str, ...] = ()
    expected_revisions: dict[str, int] = Field(default_factory=dict)
    outputs: tuple[SemanticClaim, ...]
    reason: str = Field(min_length=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    dependent_scope: tuple[str, ...] = ()


class PatchResult(BaseModel):
    """Atomic application outcome, including old-to-new claim lineage."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    applied: bool
    reason: str
    snapshot: SemanticSnapshot
    lineage: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class ReviewDecision(BaseModel):
    """Reviewer decision tied to an exact snapshot and claim revision."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot_id: str
    claim_id: str
    revision: int = Field(ge=1)
    status: SemanticStatus
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    reviewer: str = Field(min_length=1)


class CandidateDisposition(BaseModel):
    """One stage 2 occurrence and its semantic reconciliation status."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    status: Literal["pending", "retained", "merged", "unsupported", "quarantined", "overridden"] = (
        "pending"
    )
    claim_ids: tuple[str, ...] = ()


class SourceSnapshot(BaseModel):
    """Initial source-first proposals and conserved stage 2 occurrences."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot: SemanticSnapshot
    candidate_dispositions: tuple[CandidateDisposition, ...]
    reviewable_policy_ids: tuple[str, ...] = ()
    encodable_policy_ids: tuple[str, ...] = ()


class SourceReviewAudit(BaseModel):
    """Auditable source-first pass, distinct from completed semantic review."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: str = "1.1"
    run_id: str
    document_hash: str
    intake_digest: str
    prompt_hash: str
    coverage_complete: bool
    semantic_complete: bool = False
    interrupted: bool = False
    windows: tuple[WindowAudit, ...]
    candidate_dispositions: tuple[CandidateDisposition, ...]
    source_snapshot: SemanticSnapshot
    reviewable_policy_ids: tuple[str, ...] = ()
    encodable_policy_ids: tuple[str, ...] = ()
