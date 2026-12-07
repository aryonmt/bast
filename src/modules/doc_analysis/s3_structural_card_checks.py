"""Isolated per-card structural and referential validation for stage 3."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from src.modules.doc_analysis.s3_structural_card_common import (
    VALID_CARD_TYPES,
    VALID_DATA_SCOPE_KINDS,
    VALID_EFFECTS,
    VALID_FIELD_MODES,
    VALID_NUMERIC_AGGREGATIONS,
    VALID_NUMERIC_OPERATORS,
    VALID_REPRESENTATIONS,
    VALID_RESTRICTION_AXES,
    VALID_SEVERITIES,
    ValidRefIndex,
    check_action,
    check_actor_roles,
    check_block_links,
    check_conditions,
    check_field_ref,
    check_value_shapes,
    make_error,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.domain.structural_model import StructuralError, ValidationStatus


def _check_role_permission(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs = check_actor_roles(card.get("actor_roles"), idx, required=True)
    actions = card.get("business_actions")
    if not isinstance(actions, list) or not actions:
        errs.append(make_error("MISSING_ACTIONS", "business_actions must be non-empty"))
    else:
        for action in actions:
            errs.extend(check_action(action, idx, "business_actions"))
    if card.get("effect") not in VALID_EFFECTS:
        errs.append(make_error("INVALID_EFFECT", f"Invalid effect: {card.get('effect')}", "effect"))
    for rest in card.get("restrictions", []):
        if (
            not isinstance(rest, dict)
            or rest.get("axis") not in VALID_RESTRICTION_AXES
            or not isinstance(rest.get("closed"), bool)
        ):
            errs.append(make_error("INVALID_RESTRICTION", f"Invalid restriction: {rest}"))
    errs.extend(check_conditions(card.get("conditions"), idx, required=False))
    return errs


def _check_fields_scope(fields: object, res: object, idx: ValidRefIndex) -> list[StructuralError]:
    if not isinstance(fields, dict) or fields.get("mode") not in VALID_FIELD_MODES:
        return [make_error("INVALID_FIELDS_SCOPE", f"Invalid fields scope: {fields}", "fields")]
    frefs = fields.get("field_refs", [])
    if not isinstance(frefs, list) or (fields["mode"] in {"allowlist", "denylist"} and not frefs):
        return [make_error("MISSING_FIELD_REFS", "allowlist/denylist requires field_refs")]
    if not isinstance(res, str):
        return []
    errs: list[StructuralError] = []
    for fref in frefs:
        errs.extend(check_field_ref(fref, res, idx))
    return errs


def _check_data_scope(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs = check_actor_roles(card.get("actor_roles"), idx, required=True)
    if (
        not isinstance(card.get("actions"), list)
        or not card["actions"]
        or any(not action.strip() for action in card["actions"])
    ):
        errs.append(make_error("MISSING_ACTIONS", "actions must be non-empty", "actions"))
    res = card.get("resource_ref")
    if not isinstance(res, str) or res not in idx.entities:
        errs.append(
            make_error("BROKEN_REFERENCE", f"Unknown resource_ref: {res!r}", "resource_ref")
        )
    if card.get("effect") not in VALID_EFFECTS:
        errs.append(make_error("INVALID_EFFECT", f"Invalid effect: {card.get('effect')}", "effect"))
    scope = card.get("scope")
    if not isinstance(scope, dict) or scope.get("kind") not in VALID_DATA_SCOPE_KINDS:
        errs.append(make_error("INVALID_SCOPE", f"Invalid scope: {scope}", "scope"))
    elif scope.get("kind") == "explicit_condition":
        detail = scope.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            errs.append(
                make_error(
                    "MISSING_SCOPE_DETAIL",
                    "explicit_condition scope needs a non-empty detail",
                    "scope.detail",
                )
            )
    errs.extend(_check_fields_scope(card.get("fields", {"mode": "all"}), res, idx))
    return errs


def _check_ownership(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs: list[StructuralError] = []
    res = card.get("resource_ref")
    if not isinstance(res, str) or res not in idx.entities:
        errs.append(
            make_error("BROKEN_REFERENCE", f"Unknown resource_ref: {res!r}", "resource_ref")
        )
    rel = card.get("owner_relation")
    if not isinstance(rel, dict) or not str(rel.get("owner_kind", "")).strip():
        errs.append(make_error("INVALID_OWNER_RELATION", "owner_relation.owner_kind is required"))
    elif rel.get("owner_field_ref") is not None and isinstance(res, str):
        errs.extend(check_field_ref(rel["owner_field_ref"], res, idx))
    return errs


def _check_workflow(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs: list[StructuralError] = []
    res = card.get("resource_ref")
    if not isinstance(res, str) or res not in idx.entities:
        errs.append(
            make_error("BROKEN_REFERENCE", f"Unknown resource_ref: {res!r}", "resource_ref")
        )
    if not str(card.get("from_state", "")).strip() or not str(card.get("to_state", "")).strip():
        errs.append(make_error("MISSING_STATES", "from_state and to_state must be non-empty"))
    errs.extend(check_action(card.get("business_action"), idx, "business_action"))
    if card.get("transition_effect") not in VALID_EFFECTS:
        errs.append(make_error("INVALID_EFFECT", "transition_effect must be allow or deny"))
    errs.extend(check_actor_roles(card.get("actor_roles", []), idx, required=False))
    errs.extend(check_conditions(card.get("conditions"), idx, required=False))
    return errs


def _check_numeric_target(target: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs: list[StructuralError] = []
    res = target.get("resource_ref")
    if not isinstance(res, str) or res not in idx.entities:
        errs.append(make_error("BROKEN_REFERENCE", f"Unknown target.resource_ref: {res!r}"))
    kind = target.get("kind")
    if kind == "resource_field":
        if not target.get("field_ref"):
            errs.append(make_error("MISSING_FIELD_REF", "resource_field target requires field_ref"))
        elif isinstance(res, str):
            errs.extend(check_field_ref(target["field_ref"], res, idx))
    elif kind == "execution_count":
        if target.get("field_ref") is not None:
            errs.append(
                make_error("INVALID_NUMERIC_TARGET", "execution_count must have field_ref=null")
            )
        if target.get("business_action") is None:
            errs.append(
                make_error("INVALID_NUMERIC_TARGET", "execution_count requires business_action")
            )
    else:
        errs.append(make_error("INVALID_NUMERIC_TARGET", f"Invalid target.kind: {kind}"))
    if target.get("business_action") is not None:
        errs.extend(check_action(target["business_action"], idx, "target.business_action"))
    return errs


def _check_numeric_limit(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs: list[StructuralError] = []
    if card.get("operator") not in VALID_NUMERIC_OPERATORS:
        errs.append(make_error("INVALID_OPERATOR", f"Invalid operator: {card.get('operator')}"))
    if card.get("aggregation") not in VALID_NUMERIC_AGGREGATIONS:
        errs.append(
            make_error("INVALID_AGGREGATION", f"Invalid aggregation: {card.get('aggregation')}")
        )
    val = card.get("value")
    if (
        isinstance(val, bool)
        or not isinstance(val, (int, float))
        or (isinstance(val, float) and not math.isfinite(val))
    ):
        errs.append(
            make_error("INVALID_NUMERIC_VALUE", f"value must be numeric, got {val!r}", "value")
        )
    target = card.get("target")
    if not isinstance(target, dict):
        return [*errs, make_error("INVALID_TARGET", "target object is required", "target")]
    errs.extend(_check_numeric_target(target, idx))
    refs = card.get("applies_to_rule_refs", [])
    if not refs and target.get("business_action") is None:
        errs.append(make_error("ORPHAN_NUMERIC_LIMIT", "Needs applies_to_rule_refs or action"))
    for ref in refs:
        if ref not in idx.card_types or ref == card.get("local_id"):
            errs.append(make_error("BROKEN_REFERENCE", f"Unknown applies_to_rule_ref: {ref!r}"))
        elif idx.card_types[ref] == "numeric_limit":
            errs.append(make_error("INVALID_RULE_REF", f"Cannot reference numeric_limit {ref!r}"))
    return errs


def _check_operation_constraint(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs = check_conditions(card.get("conditions"), idx, required=True)
    action = card.get("business_action")
    refs = card.get("applies_to_rule_refs", [])
    if action is None and not refs:
        errs.append(
            make_error("ORPHAN_CONSTRAINT", "Needs business_action or applies_to_rule_refs")
        )
    if action is not None:
        errs.extend(check_action(action, idx, "business_action"))
    for ref in refs:
        if ref not in idx.card_types or ref == card.get("local_id"):
            errs.append(make_error("BROKEN_REFERENCE", f"Invalid applies_to_rule_ref: {ref!r}"))
    return errs


def _check_sensitive_operation(card: dict[str, Any], idx: ValidRefIndex) -> list[StructuralError]:
    errs = check_action(card.get("business_action"), idx, "business_action")
    sens = card.get("sensitivity")
    has_sens = (
        isinstance(sens, dict)
        and bool(str(sens.get("category", "")).strip())
        and bool(str(sens.get("business_impact", "")).strip())
    )
    if not has_sens:
        errs.append(
            make_error("INVALID_SENSITIVITY", "sensitivity.category & business_impact required")
        )
    sev = card.get("declared_severity")
    if sev is not None and sev not in VALID_SEVERITIES:
        errs.append(make_error("INVALID_SEVERITY", f"Invalid declared_severity: {sev!r}"))
    return errs


_TYPE_VALIDATORS: dict[str, Callable[[dict[str, Any], ValidRefIndex], list[StructuralError]]] = {
    "role_permission": _check_role_permission,
    "data_scope_permission": _check_data_scope,
    "ownership": _check_ownership,
    "workflow_transition": _check_workflow,
    "operation_constraint": _check_operation_constraint,
    "numeric_limit": _check_numeric_limit,
    "sensitive_operation": _check_sensitive_operation,
}


def _check_text_only(card: dict[str, Any]) -> list[StructuralError]:
    errs: list[StructuralError] = []
    summary = card.get("unstructured_summary")
    if not isinstance(summary, str) or not summary.strip():
        errs.append(make_error("MISSING_UNSTRUCTURED_SUMMARY", "text_only needs summary"))
    if not any(
        flag.strip() for flag in (*card.get("review_flags", []), *card.get("uncertainties", []))
    ):
        errs.append(make_error("MISSING_TEXT_ONLY_FLAG", "text_only needs flag/uncertainty"))
    return errs


def validate_single_card(
    card: dict[str, Any],
    idx: ValidRefIndex,
    *,
    is_duplicate_id: bool = False,
) -> tuple[ValidationStatus, list[StructuralError]]:
    """Validate one rule card in isolation and return its status and errors."""
    shape_errors = check_value_shapes(card)
    if shape_errors:
        return "rejected", shape_errors
    errs: list[StructuralError] = []
    local_id = card.get("local_id")
    if not isinstance(local_id, str) or not local_id.strip():
        errs.append(make_error("INVALID_LOCAL_ID", "Card local_id must be a non-empty string"))
    if is_duplicate_id:
        errs.append(make_error("DUPLICATE_LOCAL_ID", f"Duplicate card local_id: {local_id}"))
    ctype = card.get("type")
    if ctype not in VALID_CARD_TYPES:
        errs.append(make_error("INVALID_CARD_TYPE", f"Unsupported card type: {ctype!r}", "type"))
    rep = card.get("representation", "structured")
    if rep not in VALID_REPRESENTATIONS:
        errs.append(make_error("INVALID_REPRESENTATION", f"Invalid representation: {rep!r}"))
    errs.extend(check_block_links(card, idx.blocks))
    if rep == "text_only":
        errs.extend(_check_text_only(card))
        return ("rejected", errs) if errs else ("valid_text_only", [])
    validator = _TYPE_VALIDATORS.get(str(ctype))
    if validator is not None:
        errs.extend(validator(card, idx))
    return ("rejected", errs) if errs else ("valid", [])
