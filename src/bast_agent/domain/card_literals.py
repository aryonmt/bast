"""Literal value sets used by the business rule card models (kept apart to keep cards.py small)."""

from typing import Literal

CardRepresentation = Literal["structured", "text_only"]
SourceRelation = Literal["primary", "condition", "exception", "definition", "supporting"]
RestrictionAxis = Literal[
    "actor_allowlist", "actor_capability_allowlist", "resource_scope", "condition_scope"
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
    "per_request", "per_resource", "per_actor", "per_period", "aggregate", "unknown"
]
