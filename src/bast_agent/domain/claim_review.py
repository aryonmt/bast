"""Structured draft for a source-backed permission rule."""

from pydantic import BaseModel, ConfigDict

from bast_agent.domain.policy import ClosedRoles, Effect, PolicyScope, Predicate


class PolicyDraft(BaseModel):
    """Policy meaning proposed from one evidenced source claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    scope: PolicyScope
    effect: Effect
    predicates: tuple[Predicate, ...] = ()
    closed_roles: ClosedRoles | None = None
