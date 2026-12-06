"""Deterministic compatibility rules between business actions and OpenAPI operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from src.domain.system_map import ApiOperation, OperationMapping

__all__ = [
    "action_fits_operation",
    "catalog_operations_unmapped",
    "discriminator_field",
    "path_segments",
]

_READ_ACTIONS = frozenset({"read", "view", "list", "search", "get", "download", "export"})
_CHANGE_ACTIONS = frozenset({"update", "edit", "modify", "change"})
_CREATE_ACTIONS = frozenset({"create", "add", "register"})
_CREATE_PREFIXES = ("create", "add", "new", "register")
_INFRA_TOKENS = ("login", "logout", "health", "ready", "metrics", "openapi")


def path_segments(path: str) -> tuple[str, ...]:
    """Return the literal (non-parameter) segments of an OpenAPI path."""
    return tuple(seg for seg in path.strip("/").split("/") if seg and not seg.startswith("{"))


def _last_segment(path: str) -> str:
    parts = [seg for seg in path.strip("/").split("/") if seg]
    return parts[-1] if parts else ""


def action_fits_operation(action: str, op: ApiOperation) -> bool:
    """Tell whether the HTTP method and path shape can realize the business action."""
    verb = action.strip().lower()
    if verb in _READ_ACTIONS:
        return op.method == "GET"
    if verb in _CREATE_ACTIONS:
        return op.method in {"POST", "PUT"}
    if verb in _CHANGE_ACTIONS:
        if op.method == "GET":
            return False
        # Only a collection create is no update: other POST sub-paths (freeze, upload) change state.
        creates = op.operation_id.lower().startswith(_CREATE_PREFIXES)
        last = _last_segment(op.path)
        return not (
            op.method == "POST" and creates and not last.startswith("{") and last.lower() != verb
        )
    return True


def catalog_operations_unmapped(
    catalog_ops: Iterable[ApiOperation],
    mappings: Sequence[OperationMapping],
    auth_operation_id: str | None,
) -> int:
    """Count business-facing catalog operations that no operation mapping references."""
    used = {op_id for mapping in mappings for op_id in mapping.operation_ids}
    return sum(
        1
        for op in catalog_ops
        if op.operation_id not in used
        and op.operation_id != auth_operation_id
        and not any(token in op.operation_id.lower() for token in _INFRA_TOKENS)
    )


def discriminator_field(op: ApiOperation) -> str | None:
    """Pick the request-body field that selects the outcome of a shared operation."""
    fields = op.request_body_fields
    required = [item for item in fields if item.required]
    if len(required) == 1:
        return required[0].name
    return fields[0].name if len(fields) == 1 else None
