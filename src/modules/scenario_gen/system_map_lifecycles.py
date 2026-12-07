"""Deterministic validation of stage-6 entity lifecycles."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.domain.system_map import ApiOperation, EntityLifecycle, OperationMapping, RejectedMapping

if TYPE_CHECKING:
    from src.domain.system_map import SystemMapHints

__all__ = ["validate_lifecycles"]


def validate_lifecycles(  # noqa: PLR0913 - keyword-only inputs of one validator step
    *,
    draft_items: list[EntityLifecycle],
    entities: tuple[tuple[str, str], ...],
    ops_by_id: dict[str, ApiOperation],
    mappings: tuple[OperationMapping, ...],
    valid_observer_roles: set[str],
    hints: SystemMapHints | None,
    rejected: list[RejectedMapping],
) -> tuple[EntityLifecycle, ...]:
    """Validate lifecycle operations, observer roles and entity ownership of each operation."""
    valid_ops = set(ops_by_id)
    by_id = {item.resource_id: item for item in draft_items}
    observer_hints = hints.observer_roles if hints else {}
    all_ids = sorted({eid for eid, _ in entities} | set(by_id))
    result: list[EntityLifecycle] = []
    for resource_id in all_ids:
        item = by_id.get(resource_id)
        own_ops = {
            op_id for m in mappings if m.resource_id == resource_id for op_id in m.operation_ids
        }
        foreign_ops = {
            op_id for m in mappings if m.resource_id != resource_id for op_id in m.operation_ids
        } - own_ops
        foreign_read_ops = {
            op_id for op_id in foreign_ops if not _shares_entity_path(op_id, own_ops, ops_by_id)
        }
        create_op = _check_entity_op(
            _check_optional_op(
                item.create_op if item else None,
                valid_ops,
                f"{resource_id}.create_op",
                rejected,
            ),
            foreign_ops,
            ops_by_id,
            target=f"{resource_id}.create_op",
            reads=False,
            rejected=rejected,
        )
        read_op = _check_entity_op(
            _check_optional_op(
                item.read_op if item else None,
                valid_ops,
                f"{resource_id}.read_op",
                rejected,
            ),
            foreign_read_ops,
            ops_by_id,
            target=f"{resource_id}.read_op",
            reads=True,
            rejected=rejected,
        )
        list_ops: list[str] = []
        for op_id in item.list_search_ops if item else ():
            checked = _check_optional_op(
                op_id, valid_ops, f"{resource_id}.list_search_ops", rejected
            )
            if checked and checked not in list_ops:
                list_ops.append(checked)
        raw_observer = observer_hints.get(resource_id, item.observer_role if item else None)
        observer = _check_observer_role(
            raw_observer, valid_observer_roles, f"{resource_id}.observer_role", rejected
        )
        create_op, read_op, list_ops = _backfill_lifecycle_ops(
            create_op=create_op,
            read_op=read_op,
            list_ops=list_ops,
            own_ops=own_ops,
            foreign_ops=foreign_ops,
            ops_by_id=ops_by_id,
        )
        result.append(
            EntityLifecycle(
                resource_id=resource_id,
                create_op=create_op,
                read_op=read_op,
                list_search_ops=list_ops,
                observer_role=observer,
                notes=item.notes if item else "",
            )
        )
    return tuple(result)


def _check_entity_op(
    op_id: str | None,
    foreign_ops: set[str],
    ops_by_id: dict[str, ApiOperation],
    *,
    target: str,
    reads: bool,
    rejected: list[RejectedMapping],
) -> str | None:
    """Keep a lifecycle operation unless it has the wrong method or is mapped to another entity."""
    if op_id is None:
        return None
    is_get = ops_by_id[op_id].method == "GET"
    if is_get != reads or op_id in foreign_ops:
        rejected.append(
            RejectedMapping(
                section="entity_lifecycles",
                target=target,
                invalid_ref=op_id,
                reason="lifecycle_op_not_for_entity",
            )
        )
        return None
    return op_id


def _check_observer_role(
    role: str | None,
    valid_roles: set[str],
    target: str,
    rejected: list[RejectedMapping],
) -> str | None:
    if role is None or not valid_roles or role in valid_roles:
        return role
    rejected.append(
        RejectedMapping(
            section="entity_lifecycles",
            target=target,
            invalid_ref=role,
            reason="observer_role_unknown",
        )
    )
    return None


def _check_optional_op(
    op_id: str | None,
    valid_ops: set[str],
    target: str,
    rejected: list[RejectedMapping],
) -> str | None:
    if op_id is None:
        return None
    if op_id not in valid_ops:
        rejected.append(
            RejectedMapping(
                section="entity_lifecycles",
                target=target,
                invalid_ref=op_id,
                reason="operation_id_not_in_openapi",
            )
        )
        return None
    return op_id


def _shares_entity_path(op_id: str, own_ops: set[str], ops_by_id: dict[str, ApiOperation]) -> bool:
    op = ops_by_id.get(op_id)
    if op is None or not own_ops:
        return False
    prefix = op.path.rstrip("/")
    if not prefix:
        return False
    for own_id in own_ops:
        own = ops_by_id.get(own_id)
        if own is not None and (
            own.path.rstrip("/") == prefix or own.path.startswith(f"{prefix}/")
        ):
            return True
    return False


def _base_collection_path(path: str) -> str:
    """Return the path prefix up to the first path parameter segment, normalized."""
    parts = [seg for seg in path.split("/") if seg]
    prefix: list[str] = []
    for seg in parts:
        if seg.startswith("{"):
            break
        prefix.append(seg)
    return "/" + "/".join(prefix) if prefix else ""


def _is_detail_get(op: ApiOperation, bases: set[str]) -> bool:
    norm = op.path.rstrip("/")
    return (
        op.method == "GET"
        and norm.endswith("}")
        and norm.count("{") == 1
        and _base_collection_path(norm) in bases
    )


def _backfill_lifecycle_ops(
    *,
    create_op: str | None,
    read_op: str | None,
    list_ops: list[str],
    own_ops: set[str],
    foreign_ops: set[str],
    ops_by_id: dict[str, ApiOperation],
) -> tuple[str | None, str | None, list[str]]:
    """Deterministically backfill missing REST create/read/list ops from the entity's own paths."""
    if not own_ops or (create_op and read_op and list_ops):
        return create_op, read_op, list_ops
    bases = {_base_collection_path(ops_by_id[oid].path) for oid in own_ops if oid in ops_by_id} - {
        ""
    }
    if not bases:
        return create_op, read_op, list_ops
    for oid, op in ops_by_id.items():
        if oid in foreign_ops:
            continue
        norm = op.path.rstrip("/")
        if create_op is None and op.method == "POST" and norm in bases:
            create_op = oid
        elif read_op is None and _is_detail_get(op, bases):
            read_op = oid
        elif op.method == "GET" and norm in bases and oid not in list_ops:
            list_ops.append(oid)
    return create_op, read_op, list_ops
