"""Build bounded, token-efficient slices for stage-7 scenario generation."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.modules.scenario_gen.scenario_slicing_context import (
    _excerpt_blocks,
    _global_map_excerpt,
    _map_excerpt_for_resources,
    _raw_blocks,
    _referenced_block_ids,
    _render_blocks,
    _slice_vocabulary,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

MAX_FULL_DOC_BYTES = 200_000
MAX_RULES_PER_SLICE = 40
_MAX_UNCOVERED_OPS_PER_SLICE = 20
_MAX_UNMAPPED_GETS = 35
_HIGH_RISK_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_HEALTH_PATHS = frozenset({"/health", "/ready", "/metrics", "/openapi.json"})
_SENSITIVE_PATH_PATTERN = re.compile(
    "download|attachment|document|summary|report|export|owner|user|"
    "directory|audit|detail|profile|rfq|bid"
)


@dataclass(frozen=True, slots=True)
class ScenarioSlice:
    """One bounded generation unit fed to the LLM alongside document context."""

    slice_id: str
    kind: str
    resource_id: str | None
    document_text: str
    claims: tuple[dict[str, Any], ...]
    rule_candidates: tuple[dict[str, Any], ...]
    principles: tuple[dict[str, Any], ...]
    family_readiness: tuple[dict[str, Any], ...]
    system_map_hint: dict[str, Any] | None
    vocabulary: dict[str, Any] | None = None
    resource_ids: tuple[str, ...] = ()
    target_operations: tuple[dict[str, Any], ...] = ()
    unmapped_get_ops: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class _SliceContext:
    blocks: list[dict[str, Any]]
    full_doc: str | None
    active_map: Mapping[str, Any] | None
    api_catalog: Mapping[str, Any] | None
    vocabulary: dict[str, Any]


def build_scenario_slices(
    package: AnalysisPackage,
    system_map: Mapping[str, Any] | None = None,
    api_catalog: Mapping[str, Any] | None = None,
) -> tuple[ScenarioSlice, ...]:
    """Pack stage-5 claims and uncompiled candidates into balanced slices plus one global slice."""
    blocks = _raw_blocks(package)
    full_doc = _render_blocks(blocks)
    use_full = len(full_doc.encode("utf-8")) <= MAX_FULL_DOC_BYTES
    matrix = package.artifacts["matrix.json"]
    model = package.artifacts["model.json"]
    ctx = _SliceContext(
        blocks=blocks,
        full_doc=full_doc if use_full else None,
        active_map=system_map if system_map and not system_map.get("skipped") else None,
        api_catalog=api_catalog,
        vocabulary=_slice_vocabulary(model),
    )

    claims_by_res, candidates_by_res = _group_rules_by_resource(matrix)
    entity_ids = sorted((set(claims_by_res) | set(candidates_by_res)) - {"_global"})
    packed = _pack_entities(entity_ids, claims_by_res, candidates_by_res, MAX_RULES_PER_SLICE)

    slices = _build_entity_slices(packed, _group_readiness(matrix), ctx)
    cross = _build_cross_entity_slice(
        matrix=matrix,
        model=model,
        global_claims=claims_by_res.get("_global", []),
        global_cands=candidates_by_res.get("_global", []),
        ctx=ctx,
    )
    if cross is not None:
        slices.append(cross)
    return tuple(slices)


def _build_entity_slices(
    packed: list[tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]],
    readiness_by_res: Mapping[str, list[dict[str, Any]]],
    ctx: _SliceContext,
) -> list[ScenarioSlice]:
    slices: list[ScenarioSlice] = []
    used_ids: set[str] = set()
    for idx, (res_group, c_chunk, rc_chunk) in enumerate(packed, start=1):
        primary_res = res_group[0] if len(res_group) == 1 else None
        slice_id = f"entity:{primary_res}" if primary_res else f"batch:{idx:02d}"
        if slice_id in used_ids:
            slice_id = f"{slice_id}_{idx}"
        used_ids.add(slice_id)
        doc_text = (
            ctx.full_doc
            if ctx.full_doc is not None
            else _excerpt_blocks(ctx.blocks, _referenced_block_ids(c_chunk, rc_chunk))
        )
        readiness = tuple(item for rid in res_group for item in readiness_by_res.get(rid, ()))
        slices.append(
            ScenarioSlice(
                slice_id=slice_id,
                kind="entity",
                resource_id=primary_res,
                resource_ids=tuple(res_group),
                document_text=doc_text,
                claims=tuple(c_chunk),
                rule_candidates=tuple(rc_chunk),
                principles=(),
                family_readiness=readiness,
                system_map_hint=_map_excerpt_for_resources(ctx.active_map, set(res_group)),
                vocabulary=ctx.vocabulary,
            )
        )
    return slices


def _build_cross_entity_slice(
    *,
    matrix: Mapping[str, Any],
    model: Mapping[str, Any],
    global_claims: list[dict[str, Any]],
    global_cands: list[dict[str, Any]],
    ctx: _SliceContext,
) -> ScenarioSlice | None:
    principles = tuple(
        item for item in model.get("explicit_principles", ()) if isinstance(item, dict)
    )
    unmapped_gets = _unmapped_get_endpoints(ctx.active_map, ctx.api_catalog)
    if not (ctx.blocks or global_claims or global_cands or principles or unmapped_gets):
        return None
    doc_text = (
        ctx.full_doc
        if ctx.full_doc is not None
        else _excerpt_blocks(ctx.blocks, _referenced_block_ids(global_claims, global_cands))
    )
    return ScenarioSlice(
        slice_id="cross_entity",
        kind="cross_entity",
        resource_id=None,
        resource_ids=(),
        document_text=doc_text,
        claims=tuple(global_claims[:MAX_RULES_PER_SLICE]),
        rule_candidates=tuple(global_cands[:MAX_RULES_PER_SLICE]),
        principles=principles,
        family_readiness=tuple(
            f for f in matrix.get("family_readiness", ()) if isinstance(f, dict)
        ),
        system_map_hint=_global_map_excerpt(ctx.active_map),
        vocabulary=ctx.vocabulary,
        unmapped_get_ops=unmapped_gets,
    )


def build_uncovered_ops_slices(
    *,
    package: AnalysisPackage,
    system_map: Mapping[str, Any] | None,
    api_catalog: Mapping[str, Any] | None,
    covered_op_ids: set[str],
) -> tuple[ScenarioSlice, ...]:
    """Build focused gap-closure slice(s) for high-risk mapped operations with 0 scenarios."""
    if not system_map or system_map.get("skipped") or not api_catalog:
        return ()
    uncovered = _find_uncovered_high_risk_ops(
        system_map, _catalog_index(api_catalog), covered_op_ids
    )
    if not uncovered:
        return ()

    blocks = _raw_blocks(package)
    full_doc = _render_blocks(blocks)
    doc_text = (
        full_doc
        if len(full_doc.encode("utf-8")) <= MAX_FULL_DOC_BYTES
        else _render_blocks(blocks[:80])
    )
    vocabulary = _slice_vocabulary(package.artifacts["model.json"])
    claims_by_res, cands_by_res = _group_rules_by_resource(package.artifacts["matrix.json"])

    slices: list[ScenarioSlice] = []
    for idx in range(0, len(uncovered), _MAX_UNCOVERED_OPS_PER_SLICE):
        batch = uncovered[idx : idx + _MAX_UNCOVERED_OPS_PER_SLICE]
        res_ids = {str(item["resource_id"]) for item in batch}
        slices.append(
            ScenarioSlice(
                slice_id=f"uncovered_ops_{idx // _MAX_UNCOVERED_OPS_PER_SLICE + 1}",
                kind="uncovered_ops",
                resource_id=None,
                resource_ids=tuple(sorted(res_ids)),
                document_text=doc_text,
                claims=tuple(_collect_by_resources(claims_by_res, res_ids, 30)),
                rule_candidates=tuple(_collect_by_resources(cands_by_res, res_ids, 30)),
                principles=(),
                family_readiness=(),
                system_map_hint=_map_excerpt_for_resources(system_map, res_ids),
                vocabulary=vocabulary,
                target_operations=tuple(batch),
            )
        )
    return tuple(slices)


def _catalog_index(api_catalog: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(op["operation_id"]): op
        for op in api_catalog.get("operations", ())
        if isinstance(op, dict) and isinstance(op.get("operation_id"), str)
    }


def _collect_by_resources(
    grouped: Mapping[str, list[dict[str, Any]]], res_ids: set[str], limit: int
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for rid in sorted(res_ids):
        items.extend(grouped.get(rid, ()))
    return items[:limit]


def _find_uncovered_high_risk_ops(
    system_map: Mapping[str, Any],
    catalog_by_id: Mapping[str, dict[str, Any]],
    covered_op_ids: set[str],
) -> list[dict[str, Any]]:
    auth_op = (system_map.get("auth") or {}).get("operation_id")
    seen: set[str] = set()
    uncovered: list[dict[str, Any]] = []
    for item in system_map.get("operation_mappings", ()):
        if not isinstance(item, dict):
            continue
        res_id, action = str(item.get("resource_id") or ""), str(item.get("action") or "")
        for oid in item.get("operation_ids", ()):
            if not isinstance(oid, str) or oid in covered_op_ids or oid == auth_op or oid in seen:
                continue
            op = catalog_by_id.get(oid)
            if op is None or not _is_high_risk_op(op, action):
                continue
            seen.add(oid)
            uncovered.append(
                {
                    "operation_id": oid,
                    "method": op.get("method", ""),
                    "path": op.get("path", ""),
                    "summary": str(op.get("summary") or "")[:140],
                    "resource_id": res_id,
                    "action": action,
                }
            )
    return uncovered


def _is_high_risk_op(op: Mapping[str, Any], action: str) -> bool:
    if str(op.get("method", "")).upper() in _HIGH_RISK_METHODS:
        return True
    lower = f"{op.get('path', '')} {action}".lower()
    return _SENSITIVE_PATH_PATTERN.search(lower) is not None


def _mapped_op_ids(system_map: Mapping[str, Any] | None) -> set[str]:
    mapped: set[str] = set()
    for item in (system_map or {}).get("operation_mappings", ()):
        if isinstance(item, dict):
            mapped.update(str(o) for o in item.get("operation_ids", ()) if o)
    return mapped


def _score_get_endpoint(path: str, oid: str) -> int:
    lower = f"{path} {oid}".lower()
    score = 2 if "{" in path else 0
    return score + (3 if _SENSITIVE_PATH_PATTERN.search(lower) is not None else 0)


def _unmapped_get_endpoints(
    system_map: Mapping[str, Any] | None,
    api_catalog: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], ...]:
    if not api_catalog:
        return ()
    mapped_ops = _mapped_op_ids(system_map)
    candidates: list[tuple[int, dict[str, Any]]] = []
    for op in api_catalog.get("operations", ()):
        if not isinstance(op, dict) or str(op.get("method", "")).upper() != "GET":
            continue
        oid, path = str(op.get("operation_id") or ""), str(op.get("path") or "")
        if not oid or oid in mapped_ops or path in _HEALTH_PATHS:
            continue
        candidates.append(
            (
                -_score_get_endpoint(path, oid),
                {"operation_id": oid, "path": path, "summary": str(op.get("summary") or "")[:140]},
            )
        )
    candidates.sort(key=lambda pair: (pair[0], pair[1]["path"]))
    return tuple(item for _, item in candidates[:_MAX_UNMAPPED_GETS])


def _pack_entities(
    entity_ids: list[str],
    claims_by_res: Mapping[str, list[dict[str, Any]]],
    cands_by_res: Mapping[str, list[dict[str, Any]]],
    limit: int,
) -> list[tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]]:
    result: list[tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]] = []
    cur_res: list[str] = []
    cur_claims: list[dict[str, Any]] = []
    cur_cands: list[dict[str, Any]] = []
    for rid in entity_ids:
        rc, rrc = claims_by_res.get(rid, []), cands_by_res.get(rid, [])
        size = len(rc) + len(rrc)
        if size > limit:
            if cur_res:
                result.append((cur_res, cur_claims, cur_cands))
                cur_res, cur_claims, cur_cands = [], [], []
            result.extend(([rid], c, r) for c, r in _chunk_pairs(rc, rrc, limit))
            continue
        if cur_res and len(cur_claims) + len(cur_cands) + size > limit:
            result.append((cur_res, cur_claims, cur_cands))
            cur_res, cur_claims, cur_cands = [], [], []
        cur_res.append(rid)
        cur_claims.extend(rc)
        cur_cands.extend(rrc)
    if cur_res:
        result.append((cur_res, cur_claims, cur_cands))
    return result


def _evidence_blocks(item: Mapping[str, Any]) -> list[str]:
    return sorted(
        {
            str(s["block_id"])
            for s in item.get("evidence", ())
            if isinstance(s, dict) and s.get("block_id")
        }
    )


def _compact_claim(claim: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in claim.items() if k != "evidence"}
    out["block_ids"] = _evidence_blocks(claim)
    return out


def _compact_candidate(cand: dict[str, Any]) -> dict[str, Any]:
    return {
        "claim_id": cand.get("claim_id"),
        "text": cand.get("text"),
        "kind": cand.get("kind"),
        "semantic_status": cand.get("semantic_status"),
        "projection_status": cand.get("projection_status"),
        "affected_scope": cand.get("affected_scope"),
        "block_ids": _evidence_blocks(cand),
    }


def _group_rules_by_resource(
    matrix: Mapping[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    claims_by_res: dict[str, list[dict[str, Any]]] = defaultdict(list)
    compiled_ids: set[str] = set()
    for claim in matrix.get("claims", ()):
        if not isinstance(claim, dict):
            continue
        if isinstance(claim.get("claim_id"), str):
            compiled_ids.add(claim["claim_id"])
        scope = claim.get("scope")
        res_id = scope.get("resource_id") if isinstance(scope, dict) else None
        claims_by_res[str(res_id) if isinstance(res_id, str) and res_id else "_global"].append(
            _compact_claim(claim)
        )
    cands_by_res: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cand in matrix.get("rule_candidates", ()):
        if not isinstance(cand, dict):
            continue
        if cand.get("claim_id") in compiled_ids and cand.get("projection_status") == "compiled":
            continue
        cands_by_res[_candidate_resource_id(cand) or "_global"].append(_compact_candidate(cand))
    return claims_by_res, cands_by_res


def _candidate_resource_id(cand: Mapping[str, Any]) -> str | None:
    for container in (cand.get("affected_scope"), (cand.get("policy") or {}).get("scope")):
        if (
            isinstance(container, dict)
            and isinstance(container.get("resource_id"), str)
            and container["resource_id"]
        ):
            return str(container["resource_id"])
    return None


def _group_readiness(matrix: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in matrix.get("family_readiness", ()):
        if isinstance(item, dict) and isinstance(item.get("resource_id"), str):
            grouped[item["resource_id"]].append(item)
    return grouped


def _chunk_pairs(
    claims: list[dict[str, Any]],
    cands: list[dict[str, Any]],
    limit: int,
) -> list[tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
    if len(claims) + len(cands) <= limit:
        return [(claims, cands)]
    tagged = [("c", item) for item in claims] + [("rc", item) for item in cands]
    return [
        (
            [x for t, x in tagged[i : i + limit] if t == "c"],
            [x for t, x in tagged[i : i + limit] if t == "rc"],
        )
        for i in range(0, len(tagged), limit)
    ]
