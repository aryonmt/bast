"""Pure Pydantic models for the seven business rule card types of stage 2.

All references inside cards use temporary ``local_id`` identifiers (``role_XX``, ``entity_XX``,
``field_XX``, ``rule_XX``) rather than raw text names or API identifiers.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CardRepresentation = Literal["structured", "text_only"]
SourceRelation = Literal["primary", "condition", "exception", "definition", "supporting"]
RestrictionAxis = Literal[
    "actor_allowlist",
    "actor_capability_allowlist",
    "resource_scope",
    "condition_scope",
]
RuleEffect = Literal["allow", "deny"]
DataScopeKind = Literal[
    "owned_by_actor",
    "assigned_to_actor",
    "organization_scope",
    "all",
    "explicit_condition",
    "unknown",
]
FieldMode = Literal["all", "allowlist", "denylist", "unknown"]
NumericTargetKind = Literal["resource_field", "execution_count"]
NumericOperator = Literal["eq", "neq", "lt", "lte", "gt", "gte"]
NumericAggregation = Literal[
    "per_request",
    "per_resource",
    "per_actor",
    "per_period",
    "aggregate",
    "unknown",
]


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


class DataScopePermissionCard(_BaseCard):
    """Data-scope access control card."""

    type: Literal["data_scope_permission"] = "data_scope_permission"
    actor_roles: list[str] = Field(default_factory=list)
    resource_ref: str
    actions: list[str] = Field(default_factory=list)
    effect: RuleEffect
    scope: DataScope
    fields: FieldScope = Field(default_factory=lambda: FieldScope(mode="all"))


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
