"""Typed conditional permission rules and three-valued query results."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bast_agent.domain.evidence import EvidenceSpan

Effect = Literal["allow", "deny"]
PolicyEffect = Literal["allow", "deny", "require", "allow_only"]
_MIN_FIELDS_FOR_GROUP = 2


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class PolicyScope(_Frozen):
    """Business resource, action and optional field under consideration."""

    resource_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    field_id: str | None = None


class Quantity(_Frozen):
    """A comparable numeric quantity with an explicit unit."""

    value: float
    unit: str = Field(min_length=1)


class FactEquals(_Frozen):
    """A named scalar fact must equal the specified value."""

    kind: Literal["fact_equals"] = "fact_equals"
    fact: str = Field(min_length=1)
    expected: bool | int | str


class QuantityCompare(_Frozen):
    """Compare a quantity with compatible units and a stated boundary."""

    kind: Literal["quantity_compare"] = "quantity_compare"
    fact: str = Field(min_length=1)
    operator: Literal["lt", "lte", "eq", "gte", "gt"]
    threshold: Quantity


class RolesRequired(_Frozen):
    """Require any or all of an explicitly listed set of roles."""

    kind: Literal["roles_required"] = "roles_required"
    roles: tuple[str, ...] = Field(min_length=1)
    mode: Literal["any", "all"]


PredicateAtom = Annotated[FactEquals | QuantityCompare | RolesRequired, Field(discriminator="kind")]


class PredicateGroup(_Frozen):
    """A nonempty set of conditions that must all hold within one alternative."""

    predicates: tuple[PredicateAtom, ...] = Field(min_length=1)


class AnyOf(_Frozen):
    """Satisfy every condition in at least one of the stated alternatives."""

    kind: Literal["any_of"] = "any_of"
    alternatives: tuple[PredicateGroup, ...] = Field(min_length=2)


Predicate = Annotated[
    FactEquals | QuantityCompare | RolesRequired | AnyOf, Field(discriminator="kind")
]


class ClosedRoles(_Frozen):
    """An evidenced role universe and the permitted subset."""

    universe: tuple[str, ...] = Field(min_length=1)
    allowed: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _subset(self) -> "ClosedRoles":
        if not set(self.allowed).issubset(self.universe):
            msg = "Allowed roles must be inside the evidenced universe"
            raise ValueError(msg)
        return self


class PolicyClaim(_Frozen):
    """A review-supported permission with traceable conditions and evidence."""

    claim_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    scope: PolicyScope
    field_ids: tuple[str, ...] = ()
    effect: PolicyEffect
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    predicates: tuple[Predicate, ...] = ()
    closed_roles: ClosedRoles | None = None

    @model_validator(mode="after")
    def _validate_effect(self) -> "PolicyClaim":
        if self.field_ids and (
            self.scope.field_id is not None
            or len(self.field_ids) < _MIN_FIELDS_FOR_GROUP
            or len(set(self.field_ids)) != len(self.field_ids)
            or any(not item.strip() for item in self.field_ids)
        ):
            msg = "A multi-field claim must list at least two unique fields and no single field"
            raise ValueError(msg)
        if self.closed_roles is not None and self.effect != "allow":
            msg = "Closed role restriction must describe an allow"
            raise ValueError(msg)
        if self.effect == "require" and (
            not self.predicates
            or any(not isinstance(p, (FactEquals, QuantityCompare)) for p in self.predicates)
        ):
            msg = "A necessary condition must describe facts, without role predicates"
            raise ValueError(msg)
        if self.effect == "allow_only" and not any(isinstance(p, AnyOf) for p in self.predicates):
            msg = "An exclusive grant must describe its alternatives explicitly"
            raise ValueError(msg)
        return self


class PolicyUncertainty(_Frozen):
    """Unresolved policy that may change results in its affected scope."""

    scope: PolicyScope | None
    reason: str = Field(min_length=1)
    evidence: tuple[EvidenceSpan, ...] = Field(min_length=1)
    claim_id: str | None = Field(default=None, min_length=1)
    revision: int | None = Field(default=None, ge=1)


class PolicyQuery(_Frozen):
    """Business operation and known facts for one decision."""

    scope: PolicyScope
    actor_roles: tuple[str, ...] | None = None
    facts: dict[str, bool | int | str | Quantity] = Field(default_factory=dict)


class PolicyDecision(_Frozen):
    """A decision and the supporting or unresolved source records."""

    value: Literal["allow", "deny", "unknown"]
    reason: str
    claims: tuple[PolicyClaim, ...] = ()
    missing_facts: tuple[str, ...] = ()
    uncertainties: tuple[PolicyUncertainty, ...] = ()


class ProjectionDisposition(_Frozen):
    """How one semantic claim contributes to the matrix."""

    claim_id: str
    revision: int
    disposition: Literal["compiled", "not_applicable", "unsupported", "unresolved"]


class PolicyProjection(_Frozen):
    """Deterministic sparse projection and explicit completeness information."""

    schema_version: str = "1.0"
    snapshot_id: str
    claims: tuple[PolicyClaim, ...]
    uncertainties: tuple[PolicyUncertainty, ...]
    dispositions: tuple[ProjectionDisposition, ...]
    global_incomplete: bool
