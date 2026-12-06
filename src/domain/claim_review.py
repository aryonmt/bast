"""Structured draft for a source-backed permission rule."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.domain.policy import (
    ClosedRoles,
    FactEquals,
    PolicyClaim,
    PolicyEffect,
    PolicyScope,
    Predicate,
    PredicateGroup,
    QuantityCompare,
)


class PolicyDraft(BaseModel):
    """Policy meaning proposed from one evidenced source claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    scope: PolicyScope
    field_ids: tuple[str, ...] = ()
    effect: PolicyEffect
    predicates: tuple[Predicate, ...] = ()
    closed_roles: ClosedRoles | None = None


class PolicyDraftItem(BaseModel):
    """Flat model response for one already-cited assertion."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    claim_id: str
    effect: Literal["allow", "deny", "require", "allow_only", "unresolved"]
    resource_id: str = ""
    action: str = ""
    field_id: str | None = None
    field_ids: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    role_mode: Literal["any", "all"] = "any"
    role_universe: tuple[str, ...] = ()
    facts: tuple[FactEquals, ...] = ()
    limits: tuple[QuantityCompare, ...] = ()
    alternatives: tuple[PredicateGroup, ...] = ()
    unrepresented: tuple[str, ...]


class PolicyDraftAnswer(BaseModel):
    """Structured response for a bounded set of source claims."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    items: list[PolicyDraftItem]


class PolicyDraftBatch(BaseModel):
    """Audit the encoding request, preserving which claims received proposals."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    claim_ids: tuple[str, ...]
    outcome: Literal["answered", "partial", "invalid_answer", "provider_error", "not_sent"]
    proposals: tuple[PolicyClaim, ...] = ()
    model: str | None = None
    method: Literal["model", "explicit_ownership", "explicit_public_fields"] = "model"
    dropped_items: int = 0
    unrepresented: dict[str, tuple[str, ...]] = {}
    unresolved_scopes: dict[str, PolicyScope] = {}
