"""Build bounded, token-efficient slices for stage-7 scenario generation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.modules.scenario_gen.matrix_roles import claim_role_hint
from src.modules.scenario_gen.scenario_slicing_context import (
    _compact_op_spec,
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
_MAX_UNCOVERED_OPS_PER_SLICE = 10
_MAX_UNMAPPED_GETS = 35
_MAX_UNMAPPED_GETS_IN_GAP = 25
_MAX_UNCOVERED_OP_SLICES = 4
_HIGH_RISK_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_HEALTH_PATHS = frozenset({"/health", "/ready", "/metrics", "/openapi.json"})
_AUTH_SKIP_TOKENS = ("login", "logout", "change-password", "refresh-token")
_CRITICAL_OP_BONUS = 6
_CRITICAL_OP_TOKENS = (
    "force",
    "cancel",
    "withdraw",
    "summary",
    "export",
    "disburse",
    "approve",
    "delete",
    "reset",
    "profile",
    "guarantor",
    "contract",
)
_SENSITIVE_PATH_TOKENS = (
    "download",
    "attachment",
    "document",
    "summary",
    "report",
    "export",
    "queue",
    "owner",
    "user",
    "directory",
    "audit",
    "detail",
    "profile",
    "rfq",
    "bid",
    "contract",
    "collateral",
    "guarantor",
    "statement",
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
    target_claims: tuple[dict[str, Any], ...] = ()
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
    slices.extend(
        _build_cross_entity_slices(
            matrix=matrix,
            model=model,
            ctx=ctx,
            global_claims=claims_by_res.get("_global", []),
            global_cands=candidates_by_res.get("_global", []),
        )
    )
    return tuple(slices)


def _build_entity_slices(
    packed: list[tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]],
    readiness_by_res: Mapping[str, list[dict[str, Any]]],
    ctx: _SliceContext,
) -> list[ScenarioSlice]:
    slices: list[ScenarioSlice] = []
    used_ids: set[str] = set()
    unmapped_writes = _unmapped_write_ops(ctx.active_map, ctx.api_catalog)
    catalog_by_id = _catalog_index(ctx.api_catalog) if ctx.api_catalog else None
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
        hint = _map_excerpt_for_resources(
            ctx.active_map, set(res_group), unmapped_writes, catalog_by_id=catalog_by_id
        )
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
                system_map_hint=hint,
                vocabulary=ctx.vocabulary,
            )
        )
    return slices


def _build_cross_entity_slices(
    *,
    matrix: Mapping[str, Any],
    model: Mapping[str, Any],
    ctx: _SliceContext,
    global_claims: list[dict[str, Any]],
    global_cands: list[dict[str, Any]],
) -> list[ScenarioSlice]:
    principles = tuple(
        item for item in model.get("explicit_principles", ()) if isinstance(item, dict)
    )
    unmapped_gets = _unmapped_get_endpoints(ctx.active_map, ctx.api_catalog)
    if not (ctx.blocks or global_claims or global_cands or principles or unmapped_gets):
        return []
    readiness = tuple(f for f in matrix.get("family_readiness", ()) if isinstance(f, dict))
    slices: list[ScenarioSlice] = []
    for number, (claims, cands) in enumerate(
        _chunk_pairs(global_claims, global_cands, MAX_RULES_PER_SLICE), start=1
    ):
        doc_text = (
            ctx.full_doc
            if ctx.full_doc is not None
            else _excerpt_blocks(ctx.blocks, _referenced_block_ids(claims, cands))
        )
        first = number == 1
        slices.append(
            ScenarioSlice(
                slice_id="cross_entity" if first else f"cross_entity_{number}",
                kind="cross_entity",
                resource_id=None,
                resource_ids=(),
                document_text=doc_text,
                claims=tuple(claims),
                rule_candidates=tuple(cands),
                principles=principles if first else (),
                family_readiness=readiness if first else (),
                system_map_hint=_global_map_excerpt(ctx.active_map),
                vocabulary=ctx.vocabulary,
                unmapped_get_ops=unmapped_gets if first else (),
            )
        )
    return slices


def build_uncovered_ops_slices(
    *,
    package: AnalysisPackage,
    system_map: Mapping[str, Any] | None,
    api_catalog: Mapping[str, Any] | None,
    covered_op_ids: set[str],
) -> tuple[ScenarioSlice, ...]:
    """Build focused gap-closure slice(s) for API operations with 0 scenarios."""
    if not system_map or system_map.get("skipped") or not api_catalog:
        return ()
    catalog_by_id = _catalog_index(api_catalog)
    uncovered = _find_uncovered_ops(system_map, catalog_by_id, covered_op_ids)
    if not uncovered:
        return ()

    blocks = _raw_blocks(package)
    full_doc = _render_blocks(blocks)
    use_full = len(full_doc.encode("utf-8")) <= MAX_FULL_DOC_BYTES
    doc_text = full_doc if use_full else _render_blocks(blocks[:80])
    vocabulary = _slice_vocabulary(package.artifacts["model.json"])
    claims_by_res, cands_by_res = _group_rules_by_resource(package.artifacts["matrix.json"])
    slices: list[ScenarioSlice] = []
    bounded = uncovered[: _MAX_UNCOVERED_OPS_PER_SLICE * _MAX_UNCOVERED_OP_SLICES]
    for idx in range(0, len(bounded), _MAX_UNCOVERED_OPS_PER_SLICE):
        batch = bounded[idx : idx + _MAX_UNCOVERED_OPS_PER_SLICE]
        res_ids = {str(item["resource_id"]) for item in batch if item.get("resource_id")}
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
                vocabulary=vocabulary,
                system_map_hint=_map_excerpt_for_resources(
                    system_map, res_ids, catalog_by_id=catalog_by_id
                ),
                target_operations=tuple(batch),
            )
        )
    return tuple(slices)


def _catalog_index(api_catalog: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    ops = api_catalog.get("operations", ())
    return {
        str(o["operation_id"]): o
        for o in ops
        if isinstance(o, dict) and isinstance(o.get("operation_id"), str)
    }


def _collect_by_resources(
    grouped: Mapping[str, list[dict[str, Any]]], res_ids: set[str], limit: int
) -> list[dict[str, Any]]:
    return [item for rid in sorted(res_ids) for item in grouped.get(rid, ())][:limit]


def _op_priority(entry: Mapping[str, Any]) -> tuple[int, int, str]:
    mapped = bool(entry.get("resource_id"))
    is_write = str(entry.get("method") or "").upper() in _HIGH_RISK_METHODS
    oid, path = str(entry.get("operation_id") or ""), str(entry.get("path") or "")
    critical = any(tok in f"{path} {oid}".lower() for tok in _CRITICAL_OP_TOKENS)
    tier = (0 if mapped else 2) + (0 if is_write else 1)
    score = _score_get_endpoint(path, oid) + (_CRITICAL_OP_BONUS if critical else 0)
    return (tier, -score, oid)


def _find_uncovered_ops(
    system_map: Mapping[str, Any],
    catalog_by_id: Mapping[str, dict[str, Any]],
    covered_op_ids: set[str],
) -> list[dict[str, Any]]:
    auth_op = (system_map.get("auth") or {}).get("operation_id")
    seen: set[str] = set(covered_op_ids)
    if isinstance(auth_op, str):
        seen.add(auth_op)
    uncovered: list[dict[str, Any]] = []
    for item in system_map.get("operation_mappings", ()):
        if not isinstance(item, dict):
            continue
        res_id, action = str(item.get("resource_id") or ""), str(item.get("action") or "")
        for oid in item.get("operation_ids", ()):
            op = catalog_by_id.get(oid) if isinstance(oid, str) and oid not in seen else None
            if op is not None:
                seen.add(oid)
                uncovered.append(_compact_op_spec(oid, op, res_id=res_id, action=action))
    _append_unmapped_ops(catalog_by_id, seen, uncovered)
    uncovered.sort(key=_op_priority)
    return uncovered


def _append_unmapped_ops(
    catalog_by_id: Mapping[str, dict[str, Any]],
    seen: set[str],
    uncovered: list[dict[str, Any]],
) -> None:
    unmapped_gets: list[dict[str, Any]] = []
    for oid, op in sorted(catalog_by_id.items()):
        path = str(op.get("path") or "")
        if oid in seen or path in _HEALTH_PATHS:
            continue
        if any(tok in path.lower() for tok in _AUTH_SKIP_TOKENS):
            continue
        seen.add(oid)
        entry = _compact_op_spec(oid, op)
        if str(op.get("method") or "").upper() in _HIGH_RISK_METHODS:
            uncovered.append(entry)
        else:
            unmapped_gets.append(entry)
    unmapped_gets.sort(key=_op_priority)
    uncovered.extend(unmapped_gets[:_MAX_UNMAPPED_GETS_IN_GAP])


def _mapped_op_ids(system_map: Mapping[str, Any] | None) -> set[str]:
    items = (system_map or {}).get("operation_mappings", ())
    return {str(o) for i in items if isinstance(i, dict) for o in i.get("operation_ids", ()) if o}


def _score_get_endpoint(path: str, oid: str) -> int:
    lower = f"{path} {oid}".lower()
    score = 2 if "{" in path else 0
    return score + (3 if any(tok in lower for tok in _SENSITIVE_PATH_TOKENS) else 0)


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
        candidates.append((-_score_get_endpoint(path, oid), _compact_op_spec(oid, op)))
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
    ev = item.get("evidence", ())
    return sorted({str(s["block_id"]) for s in ev if isinstance(s, dict) and s.get("block_id")})


def _compact_claim(claim: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in claim.items() if k != "evidence"}
    out["block_ids"] = _evidence_blocks(claim)
    hint = claim_role_hint(claim)
    if hint:
        out["role_hint"] = hint
    return out


def _compact_candidate(cand: dict[str, Any]) -> dict[str, Any]:
    return {
        "claim_id": cand.get("claim_id"),
        "text": cand.get("text"),
        "kind": cand.get("kind"),
        "semantic_status": cand.get("semantic_status"),
        "block_ids": _evidence_blocks(cand),
        "projection_status": cand.get("projection_status"),
        "affected_scope": cand.get("affected_scope"),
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
        res_id = container.get("resource_id") if isinstance(container, dict) else None
        if isinstance(res_id, str) and res_id:
            return res_id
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
    chunks: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []
    for i in range(0, len(tagged), limit):
        win = tagged[i : i + limit]
        chunks.append(([x for t, x in win if t == "c"], [x for t, x in win if t == "rc"]))
    return chunks


def _unmapped_write_ops(
    system_map: Mapping[str, Any] | None, api_catalog: Mapping[str, Any] | None
) -> list[dict[str, str]]:
    if not api_catalog:
        return []
    mapped = _mapped_op_ids(system_map)
    ops: list[dict[str, str]] = []
    for op in api_catalog.get("operations", ()):
        if not isinstance(op, dict):
            continue
        oid, path = str(op.get("operation_id") or ""), str(op.get("path") or "")
        method = str(op.get("method") or "").upper()
        if not oid or oid in mapped or method not in _HIGH_RISK_METHODS or path in _HEALTH_PATHS:
            continue
        if not any(tok in path.lower() for tok in _AUTH_SKIP_TOKENS):
            ops.append({"operation_id": oid, "method": method, "path": path})
    return ops[:25]
