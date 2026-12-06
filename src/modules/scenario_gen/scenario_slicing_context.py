"""Prepare compact document, vocabulary and system-map context for scenario slices."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

_NEIGHBOR_WINDOW = 2
_MAX_DESC_CHARS = 220
_MAX_QUERY_PARAMS = 8
_MAX_BODY_FIELDS = 12


def _raw_blocks(package: AnalysisPackage) -> list[dict[str, Any]]:
    return [b for b in package.artifacts["blocks.json"].get("blocks", ()) if isinstance(b, dict)]


def _render_blocks(blocks: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"[{b['id']}] {str(b.get('text', '')).strip()}"
        for b in blocks
        if b.get("id") and str(b.get("text", "")).strip()
    )


def _excerpt_blocks(blocks: list[dict[str, Any]], block_ids: set[str]) -> str:
    if not block_ids:
        return _render_blocks(blocks[:40])
    keep: set[int] = set()
    for idx, block in enumerate(blocks):
        if block.get("id") in block_ids:
            keep.update(range(max(0, idx - _NEIGHBOR_WINDOW), min(len(blocks), idx + 3)))
    return _render_blocks([blocks[i] for i in sorted(keep)])


def _referenced_block_ids(
    claims: list[dict[str, Any]], candidates: list[dict[str, Any]]
) -> set[str]:
    return {
        bid
        for item in (*claims, *candidates)
        for bid in item.get("block_ids", ())
        if isinstance(bid, str)
    }


def _field_names(items: object, limit: int) -> list[str]:
    if not isinstance(items, list):
        return []
    names = [
        str(item["name"])
        for item in items
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
    ]
    return names[:limit]


def _compact_op_spec(
    oid: str,
    op: Mapping[str, Any],
    *,
    res_id: str = "",
    action: str = "",
) -> dict[str, Any]:
    raw_desc = str(op.get("description") or op.get("summary") or "").strip()
    desc = " ".join(raw_desc.split())[:_MAX_DESC_CHARS]
    entry: dict[str, Any] = {
        "operation_id": oid,
        "method": op.get("method", ""),
        "path": op.get("path", ""),
        "description": desc,
        "resource_id": res_id,
        "action": action,
    }
    q_params = _field_names(op.get("query_params"), _MAX_QUERY_PARAMS)
    if q_params:
        entry["query_params"] = q_params
    b_fields = _field_names(op.get("request_body_fields"), _MAX_BODY_FIELDS)
    if b_fields:
        entry["body_fields"] = b_fields
    return entry


def _map_excerpt_for_resources(
    system_map: Mapping[str, Any] | None,
    resource_ids: set[str],
    unmapped_writes: list[dict[str, str]] | None = None,
    *,
    catalog_by_id: Mapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if system_map is None:
        return None
    op_mappings = [
        i
        for i in system_map.get("operation_mappings", ())
        if isinstance(i, dict) and i.get("resource_id") in resource_ids
    ]
    result: dict[str, Any] = {
        "operation_mappings": op_mappings,
        "entity_lifecycles": [
            i
            for i in system_map.get("entity_lifecycles", ())
            if isinstance(i, dict) and i.get("resource_id") in resource_ids
        ],
        "role_mappings": system_map.get("role_mappings", ()),
    }
    if catalog_by_id:
        details = _mapped_op_details(op_mappings, catalog_by_id)
        if details:
            result["operation_details"] = details
    if unmapped_writes:
        result["unmapped_write_ops"] = unmapped_writes
    return result


def _mapped_op_details(
    op_mappings: list[dict[str, Any]],
    catalog_by_id: Mapping[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    details: list[dict[str, Any]] = []
    for item in op_mappings:
        res_id = str(item.get("resource_id") or "")
        action = str(item.get("action") or "")
        for oid in item.get("operation_ids", ()):
            if isinstance(oid, str) and oid not in seen and oid in catalog_by_id:
                seen.add(oid)
                details.append(
                    _compact_op_spec(oid, catalog_by_id[oid], res_id=res_id, action=action)
                )
    return details


def _global_map_excerpt(system_map: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if system_map is None:
        return None
    return {
        "entity_lifecycles": system_map.get("entity_lifecycles", ()),
        "role_mappings": system_map.get("role_mappings", ()),
    }


def _slice_vocabulary(model: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "entities": [
            {"id": e.get("local_id"), "name": e.get("name"), "aliases": e.get("aliases", [])}
            for e in model.get("entities", ())
            if isinstance(e, dict) and e.get("local_id")
        ],
        "business_roles": [
            {"id": r.get("local_id"), "name": r.get("name"), "aliases": r.get("aliases", [])}
            for r in model.get("business_roles", ())
            if isinstance(r, dict) and r.get("local_id")
        ],
    }
