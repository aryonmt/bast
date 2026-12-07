"""Optional stage-6 API binding, deterministic control checks and draft normalization."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from src.domain.scenarios import (
    IMPLICIT_PRINCIPLES,
    ApiBinding,
    ControlCheck,
    ScenarioDraft,
)
from src.modules.scenario_gen.matrix_roles import index_matrix_roles
from src.modules.scenario_gen.scenario_evidence import (
    coerce_cd_evidence,
    field_missing_from_operation,
    infer_baseline_read_op,
    sanitize_evidence,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_DESTRUCTIVE_PATH_RE = re.compile(
    r"(?:^|/)(?:reset|test[-_]?data|wipe|truncate|drop|seed|deactivate)(?:/|$)", re.I
)

__all__ = [
    "BindingIndex",
    "bind_to_api",
    "build_binding_index",
    "field_missing_from_operation",
    "index_block_claims",
    "infer_baseline_read_op",
    "normalize_draft",
    "sanitize_evidence",
    "symbol_alias_map",
]

_MIN_PEER_ACCOUNTS = 2
_WRITE_INTENT_ACTIONS: frozenset[str] = frozenset(
    {"create", "add", "update", "delete", "submit", "cancel", "approve", "reject", "pay"}
)
_CLAIM_LINKED_SUB_CHECKS: frozenset[str] = frozenset(
    {
        "out_of_scope_action",
        "privilege_escalation",
        "admin_by_regular_user",
        "idor_read_others",
        "idor_modify_others",
        "direct_id_access",
        "unauthorized_final_approval",
        "skip_mandatory_step",
        "out_of_order_action",
        "post_reject_cancel_action",
        "confidential_unauthorized_read",
        "excessive_data_exposure",
        "alternate_path_leak",
    }
)
_LIMIT_WRITE_ACTIONS: tuple[str, ...] = ("create", "submit", "update", "approve")
_T09_CONTROL_EFFECTS: dict[str, str] = {
    "limit_violation": "Same actor '{role}' succeeds on {op} with value within allowed limit",
    "repeat_sensitive_op": "First execution by '{role}' on {op} succeeds before repeat attempt",
    "role_state_abuse": "Same actor '{role}' succeeds on {op} on a record owned by another user",
}
_DEFAULT_T09_EFFECT = (
    "Same actor '{role}' succeeds on {op} when resource is in valid prerequisite state"
)


@dataclass(frozen=True, slots=True)
class BindingIndex:
    """Lookup tables extracted from ``system_map.json``, ``api_catalog.json`` and ``matrix``."""

    ops_by_key: dict[tuple[str, str], list[str]]
    roles_by_key: dict[str, list[str]]
    valid_ops: frozenset[str]
    destructive_ops: frozenset[str]
    allowed_roles_by_key: dict[tuple[str, str], tuple[str, ...]]
    op_methods: dict[str, str]
    op_paths: dict[str, str] = field(default_factory=dict)
    field_id_map: dict[str, str] = field(default_factory=dict)
    op_response_fields: dict[str, frozenset[str]] = field(default_factory=dict)
    deny_roles_by_key: dict[tuple[str, str], tuple[str, ...]] = field(default_factory=dict)
    restricted_roles_by_claim: dict[str, tuple[str, ...]] = field(default_factory=dict)
    role_ids: tuple[str, ...] = ()
    unconditional_roles_by_key: dict[tuple[str, str], tuple[str, ...]] = field(default_factory=dict)
    public_scopes: frozenset[tuple[str, str]] = frozenset()


def build_binding_index(
    system_map: Mapping[str, Any],
    api_catalog: Mapping[str, Any] | None,
    matrix: Mapping[str, Any] | None = None,
) -> BindingIndex:
    """Build deterministic API, role and positive-control lookup tables from stages 5-6."""
    valid_ops, destructive_ops, op_methods, op_paths, op_fields = _index_catalog_ops(api_catalog)
    matrix_roles = index_matrix_roles(matrix)
    return BindingIndex(
        ops_by_key=_index_mapped_ops(system_map),
        roles_by_key=_index_mapped_roles(system_map),
        valid_ops=valid_ops,
        destructive_ops=destructive_ops,
        allowed_roles_by_key=_index_allowed_roles(matrix),
        op_methods=op_methods,
        op_paths=op_paths,
        field_id_map=_index_field_mappings(system_map),
        op_response_fields=op_fields,
        deny_roles_by_key=matrix_roles.deny_roles_by_key,
        restricted_roles_by_claim=matrix_roles.restricted_roles_by_claim,
        role_ids=_index_role_ids(system_map),
        unconditional_roles_by_key=matrix_roles.unconditional_roles_by_key,
        public_scopes=matrix_roles.public_scopes,
    )


def _index_role_ids(system_map: Mapping[str, Any]) -> tuple[str, ...]:
    ids = (
        item["role_id"]
        for item in system_map.get("role_mappings", ())
        if isinstance(item, dict) and isinstance(item.get("role_id"), str) and item["role_id"]
    )
    return tuple(dict.fromkeys(ids))


def bind_to_api(draft: ScenarioDraft, index: BindingIndex) -> ApiBinding:
    """Attach mapped operation IDs, test accounts, positive control_check and DELETE policy."""
    mapped_ops = _resolve_target_ops(draft, index)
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
    notes = "" if users else "Operation mapped, but no test account mapped for actor_role"
    attacker, victim, victim_users = _resolve_actor_victim(draft, users, index)
    control = _build_control_check(draft, mapped_ops[0], index)
    return ApiBinding(
        operation_ids=mapped_ops,
        account_usernames=users,
        attacker_account=attacker,
        victim_account=victim,
        victim_account_usernames=victim_users,
        binding_status="bound" if users else "partial",
        control_check=control,
        notes=notes,
    )


def _needs_write_op(draft: ScenarioDraft) -> bool:
    return (
        draft.category in {"C", "D"}
        or draft.sub_check in {"idor_modify_others", "privilege_escalation"}
        or draft.target_action.strip().lower() in _WRITE_INTENT_ACTIONS
    )


def _only_writes(ops: list[str], op_methods: Mapping[str, str]) -> list[str]:
    return [oid for oid in ops if op_methods.get(oid) != "GET"] if op_methods else ops


def _resolve_target_ops(draft: ScenarioDraft, index: BindingIndex) -> list[str]:
    suggested = [
        oid
        for oid in draft.suggested_operation_ids
        if not index.valid_ops or oid in index.valid_ops
    ]
    needs_write = _needs_write_op(draft)
    if needs_write and suggested:
        suggested = _only_writes(suggested, index.op_methods)
    action_ops = list(index.ops_by_key.get((draft.target_resource, draft.target_action), ()))
    resource_ops = {
        oid
        for (res, _act), oids in index.ops_by_key.items()
        if res == draft.target_resource
        for oid in oids
    }
    if resource_ops:
        scoped = [oid for oid in suggested if oid in resource_ops]
        mapped = scoped or action_ops
    else:
        direct = [draft.target_action] if draft.target_action in index.valid_ops else []
        mapped = action_ops or suggested or direct
    mapped = _prefer_primary_ops(mapped, index.op_methods)
    if needs_write and mapped:
        return _only_writes(mapped, index.op_methods) or _fallback_write_ops(draft, index)
    return mapped


def _fallback_write_ops(draft: ScenarioDraft, index: BindingIndex) -> list[str]:
    if draft.sub_check != "limit_violation":
        return []
    for action in _LIMIT_WRITE_ACTIONS:
        cands = [
            oid
            for oid in index.ops_by_key.get((draft.target_resource, action), ())
            if index.op_methods.get(oid) != "GET"
        ]
        if cands:
            return cands
    return []


def _resolve_actor_victim(
    draft: ScenarioDraft, users: list[str], index: BindingIndex
) -> tuple[str | None, str | None, list[str]]:
    attacker = users[0] if users else None
    victim_role = draft.victim_role.strip() if draft.victim_role else None
    if victim_role:
        v_users = index.roles_by_key.get(victim_role.lower(), [])
        victim = next((u for u in v_users if u != attacker), None)
        return attacker, victim, v_users
    if draft.category == "B" and len(users) >= _MIN_PEER_ACCOUNTS:
        return attacker, users[1], users
    return attacker, None, []


def _build_control_check(
    draft: ScenarioDraft, operation_id: str, index: BindingIndex
) -> ControlCheck | None:
    allowed = index.allowed_roles_by_key.get((draft.target_resource, draft.target_action), ())
    actor_lower = draft.actor_role.lower()
    actor_accounts = index.roles_by_key.get(actor_lower, [])
    actor_is_allowed = any(
        r.lower() == actor_lower or index.roles_by_key.get(r.lower()) == actor_accounts
        for r in allowed
    )
    if draft.category in {"C", "D"} and actor_is_allowed and actor_accounts:
        tmpl = _T09_CONTROL_EFFECTS.get(draft.sub_check, _DEFAULT_T09_EFFECT)
        return ControlCheck(
            role=draft.actor_role,
            operation_id=operation_id,
            expect_status=[200, 201],
            expect_effect=tmpl.format(role=draft.actor_role, op=operation_id),
        )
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


def _index_field_mappings(system_map: Mapping[str, Any]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for item in system_map.get("field_mappings", ()):
        if not isinstance(item, dict):
            continue
        fid = item.get("field_id")
        api_field = item.get("api_field") or item.get("schema_field")
        if isinstance(fid, str) and fid and isinstance(api_field, str) and api_field:
            fields[fid] = api_field
    return fields


def _index_catalog_ops(
    api_catalog: Mapping[str, Any] | None,
) -> tuple[
    frozenset[str],
    frozenset[str],
    dict[str, str],
    dict[str, str],
    dict[str, frozenset[str]],
]:
    valid_ops: set[str] = set()
    destructive_ops: set[str] = set()
    op_methods: dict[str, str] = {}
    op_paths: dict[str, str] = {}
    op_fields: dict[str, frozenset[str]] = {}
    for op in (api_catalog or {}).get("operations", ()):
        if isinstance(op, dict) and isinstance(op.get("operation_id"), str):
            oid = op["operation_id"]
            valid_ops.add(oid)
            op_methods[oid] = str(op.get("method") or "").upper()
            path = op.get("path")
            if isinstance(path, str) and path:
                op_paths[oid] = path
            op_fields[oid] = _extract_op_fields(op)
            if op.get("is_destructive") and (not path or _DESTRUCTIVE_PATH_RE.search(str(path))):
                destructive_ops.add(oid)
    return frozenset(valid_ops), frozenset(destructive_ops), op_methods, op_paths, op_fields


def _extract_op_fields(op: Mapping[str, Any]) -> frozenset[str]:
    names: set[str] = set()
    for key in ("response_fields", "request_body_fields"):
        for item in op.get(key) or ():
            if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
                names.add(item["name"])
    return frozenset(names)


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


_MIN_ID_PREFIX = 8


def _resolve_claim_ids(refs: Sequence[str], known: frozenset[str] | None) -> list[str]:
    """Keep known claim ids and repair a mangled one that is a unique prefix match."""
    if known is None:
        return list(refs)
    resolved: list[str] = []
    for ref in refs:
        if ref in known:
            resolved.append(ref)
            continue
        prefix = ref[:_MIN_ID_PREFIX]
        matches = [cid for cid in known if len(prefix) == _MIN_ID_PREFIX and cid.startswith(prefix)]
        if len(matches) == 1:
            resolved.append(matches[0])
    return list(dict.fromkeys(resolved))


def normalize_draft(  # noqa: PLR0913 - one lookup table per kind of reference
    raw_draft: ScenarioDraft,
    *,
    role_aliases: Mapping[str, str],
    entity_aliases: Mapping[str, str],
    block_to_claims: Mapping[str, list[str]],
    explicit_principle_ids: frozenset[str] = frozenset(),
    claims_by_scope: Mapping[tuple[str, str], tuple[str, ...]] | None = None,
    known_claim_ids: frozenset[str] | None = None,
) -> ScenarioDraft:
    """Canonicalize IDs, coerce C/D marker evidence, fix implicit principles and recover claims."""
    canon_role = role_aliases.get(
        raw_draft.actor_role.strip().lower(), raw_draft.actor_role.strip()
    )
    canon_res = entity_aliases.get(
        raw_draft.target_resource.strip().lower(), raw_draft.target_resource.strip()
    )
    ev = coerce_cd_evidence(raw_draft)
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
    claims = _resolve_claim_ids(raw_draft.claim_refs, known_claim_ids)
    scope_claims = (claims_by_scope or {}).get((canon_res, raw_draft.target_action.strip()), ())
    if (
        not claims
        and source_kind == "implicit_principle"
        and raw_draft.sub_check in _CLAIM_LINKED_SUB_CHECKS
        and scope_claims
    ):
        source_kind, principle_ref, claims = "matrix_claim", None, list(scope_claims)
    if not claims and source_kind in {"matrix_claim", "rule_candidate"}:
        recovered = [cid for bid in raw_draft.block_ids for cid in block_to_claims.get(bid, ())]
        claims = list(dict.fromkeys(recovered))
    canon_victim = (
        role_aliases.get(raw_draft.victim_role.strip().lower(), raw_draft.victim_role.strip())
        if raw_draft.victim_role and raw_draft.victim_role.strip()
        else None
    )
    return raw_draft.model_copy(
        update={
            "actor_role": canon_role,
            "victim_role": canon_victim,
            "target_resource": canon_res,
            "required_evidence": ev,
            "source_kind": source_kind,
            "principle_ref": principle_ref,
            "claim_refs": claims,
        }
    )


def _prefer_primary_ops(ops: list[str], op_methods: Mapping[str, str]) -> list[str]:
    if len(ops) <= 1 or not op_methods:
        return ops
    writes = [o for o in ops if op_methods.get(o) and op_methods.get(o) != "GET"]
    if writes and len(writes) < len(ops):
        return writes
    return ops
