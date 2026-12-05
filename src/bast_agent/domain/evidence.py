"""Source locations shared by document review and policy."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EvidenceSpan(BaseModel):
    """Half-open Unicode offsets in a particular persisted block."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    block_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    evidence_hash: str

    @model_validator(mode="after")
    def _ordered(self) -> "EvidenceSpan":
        if self.end < self.start:
            msg = "Evidence range ends before it starts"
            raise ValueError(msg)
        return self
