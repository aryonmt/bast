"""Per-occurrence assessments in the semantic reconciliation pass."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bast_agent.domain.claim_review import PolicyDraftBatch
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.global_review import GlobalReviewAudit
from bast_agent.domain.symbol_inventory import OperationOccurrence, SymbolOccurrence


class CandidateAssessment(BaseModel):
    """A model's provisional assessment, grounded in source evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    status: Literal["supported", "unsupported", "uncertain"]
    reason: str = Field(min_length=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    claim_ids: tuple[str, ...] = ()


class CandidateReviewAnswer(BaseModel):
    """Structured answer for a bounded set of candidates."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    assessments: tuple[CandidateAssessment, ...] = ()


class CandidateReviewAudit(BaseModel):
    """Outcome for one occurrence; missing or invalid answers are never support."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    outcome: Literal[
        "assessed", "invalid_answer", "not_answered", "not_sent", "provider_error", "overridden"
    ]
    batch_id: int | None = None
    omitted_context: tuple[str, ...] = ()
    downgraded_by_omitted_context: bool = False
    assessment: CandidateAssessment | None = None
    source_spans: tuple[EvidenceSpan, ...] = ()
    model: str | None = None
    model_version: str | None = None


class ReconciliationAudit(BaseModel):
    """Provisional per-candidate reviews and whole-document retrieval inventory."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: str = "1.1"
    run_id: str
    document_hash: str
    source_review_digest: str
    semantic_complete: Literal[False] = False
    interrupted: bool = False
    symbols: tuple[SymbolOccurrence, ...]
    operations: tuple[OperationOccurrence, ...] = ()
    assessments: tuple[CandidateReviewAudit, ...]
    global_reviews: tuple[GlobalReviewAudit, ...] = ()
    policy_encoding: tuple[PolicyDraftBatch, ...] = ()
