"""Optional stage-6 API binding, deterministic control checks and draft normalization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.domain.scenarios import (
    IMPLICIT_PRINCIPLES,
    ApiBinding,
    BindingStatus,
    ControlCheck,
    EvidenceType,
    ScenarioDraft,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, slots=True)
class BindingIndex:
    """Lookup tables extracted from ``system_map.json``, ``api_catalog.json`` and ``matrix``."""

    ops_by_key: dict[tuple[str, str], list[str]]
    roles_by_key: dict[str, list[str]]
    valid_ops: frozenset[str]
    destructive_ops: frozenset[str]
    allowed_roles_by_key: dict[tuple[str, str], tuple[str, ...]]


def build_binding_index(
    system_map: Mapping[str, Any],
    api_catalog: Mapping[str, Any] | None,
    matrix: Mapping[str, Any] | None = None,
) -> BindingIndex:
    """Build deterministic API, role and positive-control lookup tables from stages 5-6."""
    valid_ops, destructive_ops = _index_catalog_ops(api_catalog)
    return BindingIndex(
        ops_by_key=_index_mapped_ops(system_map),
        roles_by_key=_index_mapped_roles(system_map),
        valid_ops=valid_ops,
        destructive_ops=destructive_ops,
        allowed_roles_by_key=_index_allowed_roles(matrix),
    )


def bind_to_api(draft: ScenarioDraft, index: BindingIndex) -> ApiBinding:
    """Attach mapped operation IDs, test accounts, positive control_check and DELETE policy."""
    suggested = [
        oid
        for oid in draft.suggested_operation_ids
        if not index.valid_ops or oid in index.valid_ops
    ]
    mapped_ops = (
        suggested
        if suggested
        else list(index.ops_by_key.get((draft.target_resource, draft.target_action), ()))
    )
    users = index.roles_by_key.get(draft.actor_role.lower(), [])
    if not mapped_ops:
        return ApiBinding(
            operation_ids=[],
            account_usernames=users,
            binding_status="unmapped",
            notes="No mapped OpenAPI operation for this business action",
        )
    if index.destructive_ops and all(oid in index.destructive_ops for oid in mapped_ops):
        return ApiBinding(
            operation_ids=mapped_ops,
            account_usernames=users,
            binding_status="policy_blocked",
            notes="Blocked by safety policy: requires DELETE operation",
        )
    status: BindingStatus = "bound" if users else "partial"
    notes = "" if users else "Operation mapped, but no test account mapped for actor_role"
    control = _build_control_check(draft, mapped_ops[0], index)
    return ApiBinding(
        operation_ids=mapped_ops,
        account_usernames=users,
        binding_status=status,
        control_check=control,
        notes=notes,
    )


def _build_control_check(
    draft: ScenarioDraft, operation_id: str, index: BindingIndex
) -> ControlCheck | None:
    allowed = index.allowed_roles_by_key.get((draft.target_resource, draft.target_action), ())
    actor_lower = draft.actor_role.lower()
    actor_accounts = index.roles_by_key.get(actor_lower, [])
    for role in allowed:
        role_accounts = index.roles_by_key.get(role.lower(), [])
        if role_accounts and role.lower() != actor_lower and role_accounts != actor_accounts:
            return ControlCheck(
                role=role,
                operation_id=operation_id,
                expect_status=[200, 201],
                expect_effect=f"Authorized role '{role}' succeeds on {operation_id}",
            )
    if draft.category == "B" and actor_accounts:
        return ControlCheck(
            role=draft.actor_role,
            operation_id=operation_id,
            expect_status=[200, 201],
            expect_effect=f"Actor '{draft.actor_role}' succeeds on own resource via {operation_id}",
        )
    return None


def _index_allowed_roles(
    matrix: Mapping[str, Any] | None,
) -> dict[tuple[str, str], tuple[str, ...]]:
    buckets: dict[tuple[str, str], list[str]] = {}
    for claim in (matrix or {}).get("claims", ()):
        if not isinstance(claim, dict):
            continue
        scope = claim.get("scope")
        if not isinstance(scope, dict):
            continue
        res_id, action = scope.get("resource_id"), scope.get("action")
        if not (isinstance(res_id, str) and isinstance(action, str)):
            continue
        roles = _claim_allowed_roles(claim)
        if roles:
            bucket = buckets.setdefault((res_id, action), [])
            for role in roles:
                if role not in bucket:
                    bucket.append(role)
    return {k: tuple(v) for k, v in buckets.items()}


def _claim_allowed_roles(claim: Mapping[str, Any]) -> list[str]:
    roles: list[str] = []
    closed = claim.get("closed_roles")
    if isinstance(closed, dict) and isinstance(closed.get("allowed"), list):
        roles.extend(r for r in closed["allowed"] if isinstance(r, str))
    if claim.get("effect") == "allow":
        for pred in claim.get("predicates", ()):
            if isinstance(pred, dict) and pred.get("kind") == "roles_required":
                roles.extend(r for r in pred.get("roles", ()) if isinstance(r, str))
    return roles


def _index_mapped_ops(system_map: Mapping[str, Any]) -> dict[tuple[str, str], list[str]]:
    ops_by_key: dict[tuple[str, str], list[str]] = {}
    for item in system_map.get("operation_mappings", ()):
        if not isinstance(item, dict):
            continue
        res_id, action, op_ids = (
            item.get("resource_id"),
            item.get("action"),
            item.get("operation_ids"),
        )
        if isinstance(res_id, str) and isinstance(action, str) and isinstance(op_ids, list):
            ops_by_key[(res_id, action)] = [str(o) for o in op_ids if o]
    return ops_by_key


def _index_mapped_roles(system_map: Mapping[str, Any]) -> dict[str, list[str]]:
    roles_by_key: dict[str, list[str]] = {}
    for item in system_map.get("role_mappings", ()):
        if not isinstance(item, dict):
            continue
        users = [str(u) for u in item.get("account_usernames", ()) if u]
        for key_name in ("role_id", "role_name"):
            val = item.get(key_name)
            if isinstance(val, str) and val:
                roles_by_key[val.lower()] = users
    return roles_by_key


def _index_catalog_ops(
    api_catalog: Mapping[str, Any] | None,
) -> tuple[frozenset[str], frozenset[str]]:
    valid_ops: set[str] = set()
    destructive_ops: set[str] = set()
    for op in (api_catalog or {}).get("operations", ()):
        if isinstance(op, dict) and isinstance(op.get("operation_id"), str):
            oid = op["operation_id"]
            valid_ops.add(oid)
            if op.get("is_destructive"):
                destructive_ops.add(oid)
    return frozenset(valid_ops), frozenset(destructive_ops)


def symbol_alias_map(raw: object) -> dict[str, str]:
    """Map lower-cased local IDs, names and aliases to canonical ``local_id`` values."""
    mapping: dict[str, str] = {}
    if not isinstance(raw, list):
        return mapping
    for item in raw:
        if not isinstance(item, dict):
            continue
        lid = item.get("local_id")
        if not isinstance(lid, str) or not lid:
            continue
        mapping[lid.lower()] = lid
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            mapping[name.strip().lower()] = lid
        for alias in item.get("aliases", ()):
            if isinstance(alias, str) and alias.strip():
                mapping[alias.strip().lower()] = lid
    return mapping


def index_block_claims(matrix: Mapping[str, Any]) -> dict[str, list[str]]:
    """Map each ``block_id`` to the stage-5 claim IDs that cite it."""
    mapping: dict[str, list[str]] = {}
    for item in (*matrix.get("claims", ()), *matrix.get("rule_candidates", ())):
        if not isinstance(item, dict):
            continue
        cid = item.get("claim_id")
        if not isinstance(cid, str) or not cid:
            continue
        for span in item.get("evidence", ()):
            if isinstance(span, dict) and isinstance(span.get("block_id"), str):
                bucket = mapping.setdefault(span["block_id"], [])
                if cid not in bucket:
                    bucket.append(cid)
    return mapping


def normalize_draft(
    raw_draft: ScenarioDraft,
    *,
    role_aliases: Mapping[str, str],
    entity_aliases: Mapping[str, str],
    block_to_claims: Mapping[str, list[str]],
    explicit_principle_ids: frozenset[str] = frozenset(),
) -> ScenarioDraft:
    """Canonicalize IDs, coerce C/D marker evidence, fix implicit principles and recover claims."""
    canon_role = role_aliases.get(
        raw_draft.actor_role.strip().lower(), raw_draft.actor_role.strip()
    )
    canon_res = entity_aliases.get(
        raw_draft.target_resource.strip().lower(), raw_draft.target_resource.strip()
    )
    ev = raw_draft.required_evidence
    if ev.evidence_type == "body_has_marker":
        if raw_draft.category == "C":
            ev = ev.model_copy(update={"evidence_type": "state_is"})
        elif raw_draft.category == "D":
            new_type: EvidenceType = (
                "counter_gt" if raw_draft.sub_check == "repeat_sensitive_op" else "field_changed"
            )
            ev = ev.model_copy(update={"evidence_type": new_type})
    source_kind = raw_draft.source_kind
    principle_ref = raw_draft.principle_ref
    if source_kind == "explicit_principle" and (
        not principle_ref or principle_ref not in explicit_principle_ids
    ):
        if principle_ref in IMPLICIT_PRINCIPLES:
            source_kind = "implicit_principle"
        else:
            source_kind = "rule_candidate"
            principle_ref = None
    claims = list(raw_draft.claim_refs)
    if not claims and source_kind in {"matrix_claim", "rule_candidate"}:
        recovered = [cid for bid in raw_draft.block_ids for cid in block_to_claims.get(bid, ())]
        claims = list(dict.fromkeys(recovered))
    return raw_draft.model_copy(
        update={
            "actor_role": canon_role,
            "target_resource": canon_res,
            "required_evidence": ev,
            "source_kind": source_kind,
            "principle_ref": principle_ref,
            "claim_refs": claims,
        }
    )
