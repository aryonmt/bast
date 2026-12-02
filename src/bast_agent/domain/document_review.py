"""Evidence and outcomes of independent source review."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from bast_agent.domain.claim_review import PolicyDraft
from bast_agent.domain.evidence import EvidenceSpan as EvidenceSpan  # noqa: PLC0414 - public re-export


class SourceClaim(BaseModel):
    """A proposed assertion accompanied by exact source citations."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    text: str = Field(min_length=1)
    kind: Literal["rule", "definition", "exception", "reference", "ambiguity"]
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    semantic_status: Literal["supported", "provisional", "unsupported"]
    relevance: Literal["permission", "other", "unknown"]
    encoding_status: Literal["structured", "residual", "unresolved"]
    policy_draft: PolicyDraft | None

    @model_validator(mode="before")
    @classmethod
    def _retain_text_of_invalid_draft(cls, data: object) -> object:
        if not isinstance(data, dict) or data.get("policy_draft") is None:
            return data
        try:
            draft = PolicyDraft.model_validate(data["policy_draft"])
        except ValidationError:
            return {
                **data,
                "policy_draft": None,
                "encoding_status": "unresolved",
                "semantic_status": (
                    "unsupported" if data.get("semantic_status") == "unsupported" else "provisional"
                ),
            }
        return {**data, "policy_draft": draft}


class WindowAnswer(BaseModel):
    """Source-first model response for one primary target span."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    disposition: Literal["claims", "context_only", "uncertain"]
    claims: tuple[SourceClaim, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> "WindowAnswer":
        if (self.disposition == "claims" and not self.claims) or (
            self.disposition == "context_only" and self.claims
        ):
            msg = "Claims disposition must agree with the claims list"
            raise ValueError(msg)
        return self


class WindowBatchItem(BaseModel):
    """One separately identified answer inside a bounded source-review request."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    window_id: str = Field(min_length=1)
    answer: WindowAnswer


class WindowBatchAnswer(BaseModel):
    """Answers for zero or more target windows in one model response."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    items: tuple[WindowBatchItem, ...] = ()


class WindowAudit(BaseModel):
    """What was sent for one primary span and whether it was reviewed."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    target: EvidenceSpan
    context: tuple[EvidenceSpan, ...] = ()
    outcome: Literal["reviewed", "invalid_answer", "provider_error", "not_sent", "input_budget"]
    batch_id: int | None = None
    answer: WindowAnswer | None = None
    model: str | None = None
    model_version: str | None = None
    duration_ms: int = 0
