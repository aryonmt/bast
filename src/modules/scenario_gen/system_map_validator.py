"""Deterministic validator for stage 6: enforces OpenAPI, account and hint invariants."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    ApiOperation,
    AuthMapping,
    FieldMapping,
    MappingStatus,
    OperationMapping,
    RejectedMapping,
    RoleMapping,
    RoleMappingStatus,
    SystemMap,
    SystemMapDraft,
    SystemMapHints,
    SystemMapSummary,
)
from src.modules.scenario_gen.system_map_lifecycles import validate_lifecycles
from src.modules.scenario_gen.system_map_rules import (
    action_fits_operation,
    catalog_operations_unmapped,
    discriminator_field,
    path_segments,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.domain.system_map import EntityLifecycle


@dataclass(frozen=True, slots=True)
class BusinessInventory:
    """Authoritative business symbols and operations handed over from stage 5."""

    entities: tuple[tuple[str, str], ...]
    roles: tuple[tuple[str, str], ...]
    fields: tuple[tuple[str, str, str], ...]
    operations: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class MapIdentity:
    """Frozen run and package identity stamped onto ``system_map.json``."""

    run_id: str
    document_hash: str
    snapshot_id: str


def validate_system_map(
    *,
    identity: MapIdentity,
    inventory: BusinessInventory,
    catalog: ApiCatalog,
    draft: SystemMapDraft,
    accounts: Sequence[AccountRef],
    hints: SystemMapHints | None = None,
) -> SystemMap:
    """Validate a model-generated ``SystemMapDraft`` against OpenAPI, accounts and hints.

    Invalid operation, field, observer-role, or account references are quarantined into
    ``rejected_mappings`` without failing the run. Omitted business items are preserved
    explicitly as ``unmapped`` so nothing from stage 5 is silently dropped.

    Args:
        identity: Run, document and snapshot identity from the stage-5 manifest.
        inventory: Authoritative business entities, roles, fields and operations.
        catalog: Deterministic ``ApiCatalog`` built from the target OpenAPI spec.
        draft: Raw structured output returned by the LLM.
        accounts: Test accounts available for this run.
        hints: Optional manual overrides that take precedence over ``draft``.

    Returns:
        A validated, deterministic ``SystemMap``.
    """
    ops_by_id = {op.operation_id: op for op in catalog.operations}
    destructive_ops = {op.operation_id for op in catalog.operations if op.is_destructive}
    valid_users = {acc.username for acc in accounts}
    valid_observer_roles = (
        {rid for rid, _ in inventory.roles}
        | {name for _, name in inventory.roles}
        | {acc.role for acc in accounts}
    )
    rejected: list[RejectedMapping] = []

    auth = _validate_auth(draft.auth, ops_by_id, hints, rejected)
    ops = _validate_operations(
        draft_ops=draft.operation_mappings,
        expected_ops=inventory.operations,
        ops_by_id=ops_by_id,
        destructive_ops=destructive_ops,
        hints=hints,
        rejected=rejected,
    )
    normalized_lifecycles = _normalize_observer_roles(
        draft.entity_lifecycles, valid_observer_roles, accounts
    )
    lifecycles = validate_lifecycles(
        draft_items=normalized_lifecycles,
        entities=inventory.entities,
        ops_by_id=ops_by_id,
        mappings=ops,
        valid_observer_roles=valid_observer_roles,
        hints=hints,
        rejected=rejected,
    )
    fields = _validate_fields(
        draft_fields=draft.field_mappings,
        expected_fields=inventory.fields,
        ops_by_id=ops_by_id,
        mapped_ops=ops,
        hints=hints,
        rejected=rejected,
    )
    roles = _validate_roles(
        draft_roles=draft.role_mappings,
        expected_roles=inventory.roles,
        valid_users=valid_users,
        hints=hints,
        rejected=rejected,
    )
    summary = _build_summary(ops, fields, roles, rejected).model_copy(
        update={
            "catalog_operations_unmapped": catalog_operations_unmapped(
                catalog.operations, ops, auth.operation_id
            )
        }
    )

    return SystemMap(
        run_id=identity.run_id,
        document_hash=identity.document_hash,
        snapshot_id=identity.snapshot_id,
        openapi_hash=catalog.openapi_hash,
        catalog_operation_count=len(catalog.operations),
        auth=auth,
        operation_mappings=ops,
        entity_lifecycles=lifecycles,
        field_mappings=fields,
        role_mappings=roles,
        rejected_mappings=tuple(rejected),
        summary=summary,
    )


def _validate_auth(
    auth: AuthMapping,
    ops_by_id: dict[str, ApiOperation],
    hints: SystemMapHints | None,
    rejected: list[RejectedMapping],
) -> AuthMapping:
    op_id = hints.auth_operation_id if hints and hints.auth_operation_id else auth.operation_id
    if op_id is None:
        return auth.model_copy(update={"status": "unmapped"})
    op = ops_by_id.get(op_id)
    if op is None:
        rejected.append(
            RejectedMapping(
                section="auth",
                target="auth",
                invalid_ref=op_id,
                reason="operation_id_not_in_openapi",
            )
        )
        return AuthMapping(status="unmapped", notes="Rejected unknown auth operation_id")

    body_names = {f.name for f in op.request_body_fields}
    username_field = _check_auth_field(
        auth.username_field, body_names, "auth.username_field", rejected
    )
    credential_field = _check_auth_field(
        auth.credential_field, body_names, "auth.credential_field", rejected
    )
    return auth.model_copy(
        update={
            "operation_id": op_id,
            "username_field": username_field,
            "credential_field": credential_field,
            "status": "mapped",
        }
    )


def _check_auth_field(
    field_name: str | None,
    body_names: set[str],
    target: str,
    rejected: list[RejectedMapping],
) -> str | None:
    if field_name is None or not body_names or field_name in body_names:
        return field_name
    rejected.append(
        RejectedMapping(
            section="auth",
            target=target,
            invalid_ref=field_name,
            reason="field_not_in_auth_request_body",
        )
    )
    return None


def _validate_operations(
    *,
    draft_ops: list[OperationMapping],
    expected_ops: tuple[tuple[str, str], ...],
    ops_by_id: dict[str, ApiOperation],
    destructive_ops: set[str],
    hints: SystemMapHints | None,
    rejected: list[RejectedMapping],
) -> tuple[OperationMapping, ...]:
    valid_ops = set(ops_by_id)
    by_key = {(item.resource_id, item.action): item for item in draft_ops}
    overrides = hints.operation_overrides if hints else {}
    all_keys = sorted(set(expected_ops) | set(by_key))
    result: list[OperationMapping] = []
    for resource_id, action in all_keys:
        key_str = f"{resource_id}:{action}"
        item = by_key.get((resource_id, action))
        raw_ids: Sequence[str] = overrides.get(key_str, item.operation_ids if item else ())
        kept: list[str] = []
        for op_id in raw_ids:
            reason = _operation_rejection(
                op_id, action, ops_by_id, valid_ops, forced=key_str in overrides
            )
            if reason is None:
                if op_id not in kept:
                    kept.append(op_id)
            else:
                rejected.append(
                    RejectedMapping(
                        section="operation_mappings",
                        target=key_str,
                        invalid_ref=op_id,
                        reason=reason,
                    )
                )
        notes = item.notes if item else ""
        if any(op_id in destructive_ops for op_id in kept):
            notes = _append_note(notes, "Includes DELETE operation (blocked by safety policy)")
        status: MappingStatus = _resolve_op_status(
            kept=kept,
            original_count=len(raw_ids),
            draft_status=item.status if item else "unmapped",
            has_override=key_str in overrides,
        )
        result.append(
            OperationMapping(
                resource_id=resource_id,
                action=action,
                operation_ids=kept,
                status=status,
                notes=notes,
            )
        )
    return _with_discriminators(tuple(result), ops_by_id)


def _operation_rejection(
    op_id: str,
    action: str,
    ops_by_id: dict[str, ApiOperation],
    valid_ops: set[str],
    *,
    forced: bool,
) -> str | None:
    if op_id not in valid_ops:
        return "operation_id_not_in_openapi"
    if not forced and not action_fits_operation(action, ops_by_id[op_id]):
        return "action_method_mismatch"
    return None


def _with_discriminators(
    mappings: tuple[OperationMapping, ...], ops_by_id: dict[str, ApiOperation]
) -> tuple[OperationMapping, ...]:
    """Record which body field separates actions that share one operation of an entity."""
    users: dict[tuple[str, str], int] = {}
    for item in mappings:
        for op_id in item.operation_ids:
            users[(item.resource_id, op_id)] = users.get((item.resource_id, op_id), 0) + 1
    result: list[OperationMapping] = []
    for item in mappings:
        field_name = next(
            (
                discriminator_field(ops_by_id[op_id])
                for op_id in item.operation_ids
                if users[(item.resource_id, op_id)] > 1
            ),
            None,
        )
        result.append(item.model_copy(update={"discriminator_field": field_name}))
    return tuple(result)


def _resolve_op_status(
    *,
    kept: list[str],
    original_count: int,
    draft_status: MappingStatus,
    has_override: bool,
) -> MappingStatus:
    if not kept:
        return "unmapped"
    if has_override:
        return "mapped" if len(kept) == original_count else "partial"
    if len(kept) < original_count:
        return "partial"
    return "mapped" if draft_status == "unmapped" else draft_status


def _known_api_fields_for_resource(
    resource_id: str,
    ops_by_id: dict[str, ApiOperation],
    mapped_ops: tuple[OperationMapping, ...],
) -> tuple[set[str], bool]:
    fields: set[str] = set()
    any_untyped = False
    for mapping in mapped_ops:
        if mapping.resource_id != resource_id:
            continue
        for op_id in mapping.operation_ids:
            op = ops_by_id.get(op_id)
            if op is None:
                continue
            any_untyped = any_untyped or op.response_schema_untyped
            fields.update(f.name for f in op.request_body_fields)
            fields.update(f.name for f in op.response_fields)
            fields.update(p.name for p in op.path_params)
            fields.update(p.name for p in op.query_params)
            fields.update(path_segments(op.path))
    return fields, any_untyped


def _validate_fields(
    *,
    draft_fields: list[FieldMapping],
    expected_fields: tuple[tuple[str, str, str], ...],
    ops_by_id: dict[str, ApiOperation],
    mapped_ops: tuple[OperationMapping, ...],
    hints: SystemMapHints | None,
    rejected: list[RejectedMapping],
) -> tuple[FieldMapping, ...]:
    by_key = {(item.resource_id, item.field_id): item for item in draft_fields}
    overrides = hints.field_overrides if hints else {}
    all_keys = sorted({(rid, fid) for rid, fid, _ in expected_fields} | set(by_key))
    result: list[FieldMapping] = []
    for resource_id, field_id in all_keys:
        item = by_key.get((resource_id, field_id))
        override_val = overrides.get(f"{resource_id}:{field_id}") or overrides.get(field_id)
        api_field = override_val or (item.api_field if item else None)
        notes = item.notes if item else ""
        known_fields, any_untyped = _known_api_fields_for_resource(
            resource_id, ops_by_id, mapped_ops
        )
        if api_field and not override_val and known_fields and api_field not in known_fields:
            if any_untyped:
                notes = _append_note(notes, "Unverified in OpenAPI (untyped response schema)")
            else:
                rejected.append(
                    RejectedMapping(
                        section="field_mappings",
                        target=f"{resource_id}:{field_id}",
                        invalid_ref=api_field,
                        reason="api_field_not_in_openapi",
                    )
                )
                api_field = None
        status: MappingStatus = (
            "mapped" if override_val else (item.status if item and api_field else "unmapped")
        )
        if api_field and status == "unmapped":
            status = "mapped"
        result.append(
            FieldMapping(
                resource_id=resource_id,
                field_id=field_id,
                api_field=api_field,
                field_role=item.field_role if item else "other",
                status=status,
                notes=notes,
            )
        )
    return tuple(result)


def _validate_roles(
    *,
    draft_roles: list[RoleMapping],
    expected_roles: tuple[tuple[str, str], ...],
    valid_users: set[str],
    hints: SystemMapHints | None,
    rejected: list[RejectedMapping],
) -> tuple[RoleMapping, ...]:
    by_id = {item.role_id: item for item in draft_roles}
    name_by_id = dict(expected_roles)
    overrides = hints.role_overrides if hints else {}
    all_ids = sorted(set(name_by_id) | set(by_id))
    result: list[RoleMapping] = []
    for role_id in all_ids:
        item = by_id.get(role_id)
        role_name = name_by_id.get(role_id) or (item.role_name if item else role_id)
        raw_users: Sequence[str] = overrides.get(role_id, item.account_usernames if item else ())
        kept: list[str] = []
        for username in raw_users:
            if username in valid_users:
                if username not in kept:
                    kept.append(username)
            else:
                rejected.append(
                    RejectedMapping(
                        section="role_mappings",
                        target=role_id,
                        invalid_ref=username,
                        reason="account_username_not_provided",
                    )
                )
        status: RoleMappingStatus = (
            "unmapped"
            if not kept
            else ("mapped" if role_id in overrides or not item else item.status)
        )
        if kept and status == "unmapped":
            status = "mapped"
        result.append(
            RoleMapping(
                role_id=role_id,
                role_name=role_name,
                account_usernames=kept,
                status=status,
                notes=item.notes if item else "",
            )
        )
    return tuple(result)


def _build_summary(
    ops: tuple[OperationMapping, ...],
    fields: tuple[FieldMapping, ...],
    roles: tuple[RoleMapping, ...],
    rejected: list[RejectedMapping],
) -> SystemMapSummary:
    return SystemMapSummary(
        operations_mapped=sum(1 for item in ops if item.status == "mapped"),
        operations_partial=sum(1 for item in ops if item.status == "partial"),
        operations_unmapped=sum(1 for item in ops if item.status == "unmapped"),
        fields_mapped=sum(1 for item in fields if item.status == "mapped"),
        fields_unmapped=sum(1 for item in fields if item.status == "unmapped"),
        roles_mapped=sum(1 for item in roles if item.status == "mapped"),
        roles_unmapped=sum(1 for item in roles if item.status == "unmapped"),
        roles_ambiguous=sum(1 for item in roles if item.status == "ambiguous"),
        rejected_mappings=len(rejected),
    )


def _append_note(existing: str, extra: str) -> str:
    return f"{existing}; {extra}" if existing else extra


def _normalize_observer_roles(
    items: list[EntityLifecycle],
    valid_roles: set[str],
    accounts: Sequence[AccountRef],
) -> list[EntityLifecycle]:
    by_lower = {role.lower(): role for role in valid_roles}
    user_to_role = {acc.username.lower(): acc.role for acc in accounts if acc.username and acc.role}
    out: list[EntityLifecycle] = []
    for item in items:
        role = item.observer_role
        if role is None or role in valid_roles:
            out.append(item)
            continue
        low = role.strip().lower()
        resolved = by_lower.get(low) or user_to_role.get(low)
        if resolved is None and low:
            matches = [r for r in valid_roles if r.lower().endswith(f"_{low}")]
            if len(matches) == 1:
                resolved = matches[0]
        out.append(item.model_copy(update={"observer_role": resolved}) if resolved else item)
    return out
