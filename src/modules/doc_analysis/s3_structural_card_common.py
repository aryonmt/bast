"""Shared structural validation helpers and cross-card checks for stage 3."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from src.domain.structural_model import StructuralError

VALID_CARD_TYPES = frozenset(
    {
        "role_permission",
        "data_scope_permission",
        "ownership",
        "workflow_transition",
        "operation_constraint",
        "numeric_limit",
        "sensitive_operation",
    }
)
VALID_REPRESENTATIONS = frozenset({"structured", "text_only"})
VALID_RELATIONS = frozenset({"primary", "condition", "exception", "definition", "supporting"})
VALID_EFFECTS = frozenset({"allow", "deny"})
VALID_RESTRICTION_AXES = frozenset(
    {"actor_allowlist", "actor_capability_allowlist", "resource_scope", "condition_scope"}
)
VALID_DATA_SCOPE_KINDS = frozenset(
    {
        "owned_by_actor",
        "assigned_to_actor",
        "organization_scope",
        "all",
        "explicit_condition",
        "unknown",
    }
)
VALID_FIELD_MODES = frozenset({"all", "allowlist", "denylist", "unknown"})
VALID_NUMERIC_OPERATORS = frozenset({"eq", "neq", "lt", "lte", "gt", "gte"})
VALID_NUMERIC_AGGREGATIONS = frozenset(
    {"per_request", "per_resource", "per_actor", "per_period", "aggregate", "unknown"}
)
VALID_SEVERITIES = frozenset({"low", "medium", "high", "critical"})


@dataclass(frozen=True, slots=True)
class ValidRefIndex:
    """Lookup tables of structurally valid base-list and card identifiers."""

    blocks: set[str]
    entities: set[str]
    roles: set[str]
    field_entity: dict[str, str]
    card_types: dict[str, str]


def make_error(code: str, message: str, field: str | None = None) -> StructuralError:
    """Construct a ``StructuralError`` with code, message, and optional field."""
    return StructuralError(code=code, message=message, field=field)


def check_value_shapes(item: dict[str, Any], path: str = "") -> list[StructuralError]:
    """Reject malformed JSON field types before reference and identity checks.

    Missing fields are handled by the individual validators. Optional nullable fields
    retain their null value; arrays and reference strings must never be coerced.
    """
    string_lists = {
        "actor_roles",
        "actor_refs",
        "actions",
        "field_refs",
        "applies_to_rule_refs",
        "source_blocks",
        "states",
        "review_flags",
        "uncertainties",
        "unmapped_terms",
    }
    object_lists = {"business_actions", "restrictions", "source_links", "items"}
    objects = {
        "scope",
        "fields",
        "owner_relation",
        "target",
        "conditions",
        "sensitivity",
        "statement",
        "business_action",
    }
    strings = {
        "local_id",
        "type",
        "representation",
        "effect",
        "transition_effect",
        "kind",
        "axis",
        "mode",
        "operator",
        "aggregation",
        "resource_ref",
        "subject_ref",
        "verb",
        "label",
        "relation",
        "block_id",
        "from_state",
        "to_state",
        "owner_kind",
        "category",
        "business_impact",
        "invariant",
        "declared_severity",
        "field_ref",
        "owner_field_ref",
        "unstructured_summary",
        "detail",
        "unit",
        "period",
    }
    nullable = {
        "business_action",
        "conditions",
        "declared_severity",
        "field_ref",
        "owner_field_ref",
        "unstructured_summary",
        "detail",
        "unit",
        "period",
    }
    errors: list[StructuralError] = []
    for key, value in item.items():
        field = f"{path}.{key}" if path else key
        if value is None and key in nullable:
            continue
        invalid = (
            (key in strings and not isinstance(value, str))
            or (key in objects and not isinstance(value, dict))
            or (
                key in string_lists
                and (not isinstance(value, list) or any(not isinstance(v, str) for v in value))
            )
            or (
                key in object_lists
                and (not isinstance(value, list) or any(not isinstance(v, dict) for v in value))
            )
            or (key == "closed" and not isinstance(value, bool))
        )
        if invalid:
            errors.append(make_error("INVALID_FIELD_TYPE", f"Invalid field type: {field}", field))
        elif isinstance(value, dict):
            errors.extend(check_value_shapes(value, field))
        elif isinstance(value, list) and key in object_lists:
            for index, child in enumerate(value):
                errors.extend(check_value_shapes(child, f"{field}[{index}]"))
    return errors


def _inspect_source_links(
    source_links: list[object], allowed_blocks: set[str]
) -> tuple[set[str], bool, list[StructuralError]]:
    link_ids: set[str] = set()
    has_primary = False
    errs: list[StructuralError] = []
    for link in source_links:
        if not isinstance(link, dict):
            errs.append(make_error("INVALID_SOURCE_LINK", "Each source_link must be an object"))
            continue
        bid, rel = link.get("block_id"), link.get("relation")
        if not isinstance(bid, str) or bid not in allowed_blocks:
            errs.append(
                make_error("UNKNOWN_BLOCK_ID", f"Unknown link block_id: {bid}", "source_links")
            )
        else:
            link_ids.add(bid)
        if rel not in VALID_RELATIONS:
            errs.append(
                make_error("INVALID_SOURCE_RELATION", f"Invalid relation: {rel}", "source_links")
            )
        if rel == "primary":
            has_primary = True
    return link_ids, has_primary, errs


def check_block_links(card: dict[str, Any], allowed_blocks: set[str]) -> list[StructuralError]:
    """Validate ``source_blocks`` and ``source_links`` against ``blocks.json``."""
    source_blocks = card.get("source_blocks")
    if not isinstance(source_blocks, list) or not source_blocks:
        return [make_error("MISSING_SOURCE_BLOCKS", "source_blocks must be a non-empty list")]
    bad_blocks = [b for b in source_blocks if not isinstance(b, str) or b not in allowed_blocks]
    errs: list[StructuralError] = []
    if bad_blocks:
        errs.append(
            make_error("UNKNOWN_BLOCK_ID", f"Unknown block_ids: {bad_blocks}", "source_blocks")
        )
    source_links = card.get("source_links")
    if not isinstance(source_links, list) or not source_links:
        errs.append(make_error("MISSING_SOURCE_LINKS", "source_links must be a non-empty list"))
        return errs
    link_ids, has_primary, link_errs = _inspect_source_links(source_links, allowed_blocks)
    errs.extend(link_errs)
    if not bad_blocks and set(source_blocks) != link_ids:
        errs.append(make_error("SOURCE_LINKS_MISMATCH", "source_blocks must match source_links"))
    if card.get("representation", "structured") == "structured" and not has_primary:
        errs.append(make_error("MISSING_PRIMARY_LINK", "Structured card needs a primary link"))
    return errs


def check_action(action: object, idx: ValidRefIndex, field: str) -> list[StructuralError]:
    """Validate a ``BusinessAction`` dict and its ``resource_ref``."""
    if not isinstance(action, dict):
        return [make_error("INVALID_ACTION", f"{field} must be a BusinessAction object", field)]
    errs: list[StructuralError] = []
    verb = action.get("verb")
    if not isinstance(verb, str) or not verb.strip():
        errs.append(make_error("MISSING_ACTION_VERB", f"{field}.verb must be non-empty", field))
    ref = action.get("resource_ref")
    if not isinstance(ref, str) or ref not in idx.entities:
        errs.append(make_error("BROKEN_REFERENCE", f"Unknown entity ref {ref!r} in {field}", field))
    return errs


def _check_condition_item(item: object, idx: ValidRefIndex) -> list[StructuralError]:
    if not isinstance(item, dict):
        return [make_error("INVALID_CONDITION_ITEM", "Condition item must be an object")]
    kind = item.get("kind")
    if kind in {"state_in", "owner_relation"}:
        if item.get("resource_ref") not in idx.entities:
            return [
                make_error(
                    "BROKEN_REFERENCE", f"Unknown condition entity {item.get('resource_ref')}"
                )
            ]
        if kind == "state_in":
            states = item.get("states")
            if (
                not isinstance(states, list)
                or not states
                or any(not isinstance(state, str) or not state.strip() for state in states)
            ):
                errors = [
                    make_error("INVALID_CONDITION_ITEM", "state_in requires non-empty states")
                ]
            else:
                errors = []
        else:
            relation = item.get("relation")
            if not isinstance(relation, str) or not relation.strip():
                errors = [make_error("INVALID_CONDITION_ITEM", "owner_relation requires relation")]
            else:
                errors = []
        return errors
    if kind == "role_in":
        return check_actor_roles(item.get("actor_roles"), idx, required=True)
    return [make_error("INVALID_CONDITION_KIND", f"Unsupported condition kind: {kind}")]


def check_conditions(group: object, idx: ValidRefIndex, *, required: bool) -> list[StructuralError]:
    """Validate an AND-only ``ConditionGroup`` and all references inside its items."""
    if group is None:
        return [make_error("MISSING_CONDITIONS", "conditions required")] if required else []
    if not isinstance(group, dict) or group.get("logic", "AND") != "AND":
        return [make_error("INVALID_CONDITIONS", "conditions.logic must be 'AND'", "conditions")]
    items = group.get("items", [])
    if not isinstance(items, list) or (required and not items):
        return [
            make_error("MISSING_CONDITIONS", "conditions.items must be non-empty", "conditions")
        ]
    errs: list[StructuralError] = []
    for item in items:
        errs.extend(_check_condition_item(item, idx))
    return errs


def check_field_ref(fref: object, entity_ref: str, idx: ValidRefIndex) -> list[StructuralError]:
    """Verify ``fref`` exists in valid ``business_fields`` and belongs to ``entity_ref``."""
    if not isinstance(fref, str) or fref not in idx.field_entity:
        return [make_error("BROKEN_REFERENCE", f"Unknown field ref {fref!r}")]
    owner = idx.field_entity[fref]
    if owner != entity_ref:
        return [
            make_error(
                "BROKEN_REFERENCE",
                f"Field {fref} belongs to entity {owner}, not {entity_ref}",
            )
        ]
    return []


def check_actor_roles(
    roles: object, idx: ValidRefIndex, *, required: bool
) -> list[StructuralError]:
    """Validate ``actor_roles`` list against valid ``business_roles``."""
    if not isinstance(roles, list):
        return [make_error("MISSING_ACTOR_ROLES", "actor_roles must be a list", "actor_roles")]
    if required and not roles:
        return [make_error("MISSING_ACTOR_ROLES", "actor_roles must be non-empty", "actor_roles")]
    bad = [r for r in roles if r not in idx.roles]
    if bad:
        return [make_error("BROKEN_REFERENCE", f"Unknown actor_roles: {bad}", "actor_roles")]
    return []


def _has_closed_capability_allowlist(card: dict[str, Any]) -> bool:
    return any(
        isinstance(r, dict)
        and r.get("axis") == "actor_capability_allowlist"
        and r.get("closed") is True
        for r in card.get("restrictions", [])
    )


def detect_split_capability_allowlists(cards: list[dict[str, Any]]) -> list[StructuralError]:
    """Detect separate valid role_permission cards with closed capability allowlists on one pair."""
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for card in cards:
        if card.get("validation_status") != "valid" or card.get("type") != "role_permission":
            continue
        if not _has_closed_capability_allowlist(card):
            continue
        entities = {
            a["resource_ref"]
            for a in card.get("business_actions", [])
            if isinstance(a, dict) and isinstance(a.get("resource_ref"), str)
        }
        for role in card.get("actor_roles", []):
            for entity in entities:
                groups[(str(role), entity)].append(str(card.get("local_id")))
    return [
        make_error(
            "SPLIT_CAPABILITY_ALLOWLIST",
            f"Multiple closed actor_capability_allowlist cards for ({role}, {entity}): {cids}",
        )
        for (role, entity), cids in sorted(groups.items())
        if len(cids) >= 2  # noqa: PLR2004 - the fixed threshold of this rule
    ]
