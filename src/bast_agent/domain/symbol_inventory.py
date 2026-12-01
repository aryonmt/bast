"""Document-wide symbol occurrences derived from extraction and source text."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

OperationKind = Literal["action", "state", "resource_ref", "role_ref", "field_ref", "rule_ref"]


class SymbolOccurrence(BaseModel):
    """One extracted symbol and candidate source locations for global review."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    kind: Literal["entities", "business_roles", "business_fields"]
    local_id: str | None
    name: str
    aliases: tuple[str, ...]
    source_blocks: tuple[str, ...]
    occurrences: tuple[str, ...]


class OperationOccurrence(BaseModel):
    """One extracted action, state or explicit reference, retaining its ancestry."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    candidate_id: str
    kind: OperationKind
    value: str
    source_blocks: tuple[str, ...]
