"""Prepare compact document, vocabulary and system-map context for scenario slices."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

_NEIGHBOR_WINDOW = 2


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


def _map_excerpt_for_resources(
    system_map: Mapping[str, Any] | None, resource_ids: set[str]
) -> dict[str, Any] | None:
    if system_map is None:
        return None
    return {
        "operation_mappings": [
            i
            for i in system_map.get("operation_mappings", ())
            if isinstance(i, dict) and i.get("resource_id") in resource_ids
        ],
        "entity_lifecycles": [
            i
            for i in system_map.get("entity_lifecycles", ())
            if isinstance(i, dict) and i.get("resource_id") in resource_ids
        ],
        "role_mappings": system_map.get("role_mappings", ()),
    }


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
