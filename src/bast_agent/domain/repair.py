"""Typed issues and audit records for bounded semantic repairs."""

from pydantic import BaseModel, ConfigDict, Field

from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.semantic_model import ReviewDecision, SemanticPatch, SemanticSnapshot


class RepairIssue(BaseModel):
    """An actionable issue with source evidence and affected claims."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    issue_id: str = Field(min_length=1)
    target_ids: tuple[str, ...] = ()
    reason: str = Field(min_length=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    dependent_scope: tuple[str, ...] = ()


class RepairProposal(BaseModel):
    """Model A's proposed changes or reasoned disagreement."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    patches: tuple[SemanticPatch, ...] = ()
    disagreement: str | None = None


class RepairReviewAnswer(BaseModel):
    """Model B's explicit decisions and issues still requiring correction."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    decisions: tuple[ReviewDecision, ...] = ()
    remaining_issues: tuple[RepairIssue, ...] = ()


class RepairRound(BaseModel):
    """One proposed repair, application outcome and independent rereview."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    before: SemanticSnapshot
    issues: tuple[RepairIssue, ...]
    proposal: RepairProposal | None = None
    outcome: str
    after: SemanticSnapshot
    reviewer_decisions: tuple[ReviewDecision, ...] = ()
    proposer_model: str | None = None
    reviewer_model: str | None = None
    independent_review: bool = False
    lineage: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class RepairResult(BaseModel):
    """Final consistent snapshot and all unresolved issues after bounded cycles."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot: SemanticSnapshot
    rounds: tuple[RepairRound, ...]
    remaining_issues: tuple[RepairIssue, ...]
