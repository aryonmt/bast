"""Whole-document review issues and evidence provenance."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bast_agent.domain.document_review import EvidenceSpan


class GlobalIssue(BaseModel):
    """An evidenced unresolved cross-section issue, never an automatic merge."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["scope", "duplicate", "missing", "conflict", "exception", "other"]
    candidate_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    alternatives: tuple[str, ...] = ()


class PolicyConfirmation(BaseModel):
    """Explicit second-pass support for an unchanged, cited policy draft."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    claim_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)


class GlobalReviewAnswer(BaseModel):
    """Model-proposed cross-section issues for a bounded inventory."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    issues: tuple[GlobalIssue, ...] = ()
    policy_confirmations: tuple[PolicyConfirmation, ...] = ()


class GlobalReviewAudit(BaseModel):
    """Evidence sent and outcome for one whole-document inventory group."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_ids: tuple[str, ...]
    batch_id: int | None = None
    source_spans: tuple[EvidenceSpan, ...] = ()
    outcome: Literal["reviewed", "not_sent", "invalid_answer", "provider_error", "missing_context"]
    issues: tuple[GlobalIssue, ...] = ()
    diagnostics: tuple[GlobalIssue, ...] = ()
    cross_group_pending: bool = False
    model: str | None = None
    model_version: str | None = None
    policy_confirmation_ids: tuple[str, ...] = ()
    policy_confirmations: tuple[PolicyConfirmation, ...] = ()
