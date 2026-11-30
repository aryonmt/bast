"""Pure Pydantic models for the seven business rule card types of stage 2.

All references inside cards use temporary ``local_id`` identifiers (``role_XX``, ``entity_XX``,
``field_XX``, ``rule_XX``) rather than raw text names or API identifiers.
"""

# ruff: noqa: TC001 - pydantic resolves these field annotations at runtime, so they stay imported
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bast_agent.domain.card_hoist import hoist_role_conditions
from bast_agent.domain.card_literals import (
    CardRepresentation,
    DataScopeKind,
    FieldMode,
    NumericAggregation,
    NumericOperator,
    NumericTargetKind,
    RestrictionAxis,
    RuleEffect,
    SourceRelation,
)


class _StrictModel(BaseModel):
    """Base model forbidding unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class SourceLink(_StrictModel):
    """Link from a card to one source block with its semantic role."""

    block_id: str
    relation: SourceRelation


class BusinessAction(_StrictModel):
    """Business-level action on a business entity (never an OpenAPI operationId)."""

    verb: str
    resource_ref: str
    label: str


class Restriction(_StrictModel):
    """Direction of a 'فقط' (only) restriction on a permission card."""

    axis: RestrictionAxis
    closed: bool


class StateInCondition(_StrictModel):
    """Non-numeric condition requiring a resource to be in one of the listed states."""

    kind: Literal["state_in"] = "state_in"
    resource_ref: str
    states: list[str]


class OwnerRelationCondition(_StrictModel):
    """Non-numeric condition relating the actor to the owner of a resource."""

    kind: Literal["owner_relation"] = "owner_relation"
    resource_ref: str
    relation: str


class RoleInCondition(_StrictModel):
    """Non-numeric condition requiring the actor to hold one of the listed roles."""

    kind: Literal["role_in"] = "role_in"
    actor_roles: list[str]


ConditionItem = Annotated[
    StateInCondition | OwnerRelationCondition | RoleInCondition,
    Field(discriminator="kind"),
]


class ConditionGroup(_StrictModel):
    """Conjunction (AND-only) of supported non-numeric conditions."""

    logic: Literal["AND"] = "AND"
    items: list[ConditionItem] = Field(default_factory=list)


class DataScope(_StrictModel):
    """Scope of resources accessible under a data_scope_permission card."""

    kind: DataScopeKind
    detail: str | None = None


class FieldScope(_StrictModel):
    """Field-level visibility or mutability rule referencing business_fields."""

    mode: FieldMode
    field_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_field_refs(self) -> FieldScope:
        if self.mode in {"allowlist", "denylist"} and not self.field_refs:
            msg = f"FieldScope mode={self.mode} requires at least one field_ref"
            raise ValueError(msg)
        return self


class OwnerRelation(_StrictModel):
    """Ownership link between an entity and its owner."""

    owner_field_ref: str | None = None
    owner_kind: str


class NumericTarget(_StrictModel):
    """Target of a numeric_limit card: either a resource field or an execution count."""

    kind: NumericTargetKind
    resource_ref: str
    field_ref: str | None = None
    business_action: BusinessAction | None = None

    @model_validator(mode="after")
    def _validate_target_invariants(self) -> NumericTarget:
        if self.kind == "resource_field" and not self.field_ref:
            msg = "resource_field numeric limits require a non-null field_ref"
            raise ValueError(msg)
        if self.kind == "execution_count":
            if self.field_ref is not None:
                msg = "execution_count numeric limits must have field_ref=None"
                raise ValueError(msg)
            if self.business_action is None:
                msg = "execution_count numeric limits require business_action"
                raise ValueError(msg)
        return self


class SensitivityInfo(_StrictModel):
    """Business sensitivity classification of an operation."""

    category: str
    business_impact: str


class _BaseCard(_StrictModel):
    """Common fields shared by all seven rule card types."""

    local_id: str
    representation: CardRepresentation = "structured"
    unstructured_summary: str | None = None
    source_blocks: list[str]
    source_links: list[SourceLink]
    uncertainties: list[str] = Field(default_factory=list)
    unmapped_terms: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_source_consistency(self) -> _BaseCard:
        link_ids = {link.block_id for link in self.source_links}
        if set(self.source_blocks) != link_ids:
            msg = "source_blocks must equal the set of block_ids in source_links"
            raise ValueError(msg)
        if not self.source_blocks:
            msg = "Every card must reference at least one source block"
            raise ValueError(msg)
        return self


class RolePermissionCard(_BaseCard):
    """Role allow/deny permission card."""

    type: Literal["role_permission"] = "role_permission"
    actor_roles: list[str] = Field(default_factory=list)
    business_actions: list[BusinessAction] = Field(default_factory=list)
    effect: RuleEffect
    restrictions: list[Restriction] = Field(default_factory=list)
    conditions: ConditionGroup = Field(default_factory=ConditionGroup)

    @model_validator(mode="before")
    @classmethod
    def _hoist_role_conditions(cls, data: Any) -> Any:  # noqa: ANN401 - raw JSON before validation
        """Move roles stated as a condition into ``actor_roles`` before validation."""
        return hoist_role_conditions(data)

    @model_validator(mode="after")
    def _validate_structured_fields(self) -> RolePermissionCard:
        if self.representation == "structured":
            if not self.actor_roles:
                msg = "structured role_permission requires non-empty actor_roles"
                raise ValueError(msg)
            if not self.business_actions:
                msg = "structured role_permission requires non-empty business_actions"
                raise ValueError(msg)
        return self


class DataScopePermissionCard(_BaseCard):
    """Data-scope access control card."""

    type: Literal["data_scope_permission"] = "data_scope_permission"
    actor_roles: list[str] = Field(default_factory=list)
    resource_ref: str
    actions: list[str] = Field(default_factory=list)
    effect: RuleEffect
    scope: DataScope
    fields: FieldScope = Field(default_factory=lambda: FieldScope(mode="all"))

    @model_validator(mode="after")
    def _validate_structured_fields(self) -> DataScopePermissionCard:
        if self.representation == "structured" and (not self.actor_roles or not self.actions):
            msg = "structured data_scope_permission requires non-empty actor_roles and actions"
            raise ValueError(msg)
        return self


class OwnershipCard(_BaseCard):
    """Entity ownership definition card."""

    type: Literal["ownership"] = "ownership"
    resource_ref: str
    owner_relation: OwnerRelation


class WorkflowTransitionCard(_BaseCard):
    """Allowed or forbidden workflow state transition card."""

    type: Literal["workflow_transition"] = "workflow_transition"
    resource_ref: str
    from_state: str
    to_state: str
    business_action: BusinessAction
    actor_roles: list[str] = Field(default_factory=list)
    transition_effect: RuleEffect
    conditions: ConditionGroup = Field(default_factory=ConditionGroup)


class OperationConstraintCard(_BaseCard):
    """General non-numeric condition required for an operation."""

    type: Literal["operation_constraint"] = "operation_constraint"
    business_action: BusinessAction | None = None
    conditions: ConditionGroup = Field(default_factory=ConditionGroup)
    applies_to_rule_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_structured_fields(self) -> OperationConstraintCard:
        if self.representation == "structured":
            if not self.conditions.items:
                msg = "structured operation_constraint requires at least one condition item"
                raise ValueError(msg)
            if self.business_action is None and not self.applies_to_rule_refs:
                msg = "operation_constraint needs business_action or applies_to_rule_refs"
                raise ValueError(msg)
        return self


class NumericLimitCard(_BaseCard):
    """Standalone numeric threshold, cap, or execution-count limit card."""

    type: Literal["numeric_limit"] = "numeric_limit"
    target: NumericTarget
    operator: NumericOperator
    value: int | float
    unit: str | None = None
    aggregation: NumericAggregation
    period: str | None = None
    applies_to_rule_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_standalone_action(self) -> NumericLimitCard:
        if not self.applies_to_rule_refs and self.target.business_action is None:
            msg = "numeric_limit without applies_to_rule_refs requires target.business_action"
            raise ValueError(msg)
        return self


class SensitiveOperationCard(_BaseCard):
    """Sensitive operation classification card."""

    type: Literal["sensitive_operation"] = "sensitive_operation"
    business_action: BusinessAction
    sensitivity: SensitivityInfo
    declared_severity: str | None = None


RuleCard = Annotated[
    RolePermissionCard
    | DataScopePermissionCard
    | OwnershipCard
    | WorkflowTransitionCard
    | OperationConstraintCard
    | NumericLimitCard
    | SensitiveOperationCard,
    Field(discriminator="type"),
]
