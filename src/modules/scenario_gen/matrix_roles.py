"""Role, scope and numeric-limit lookups derived from the stage-5 policy matrix."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

__all__ = ["MatrixRoleIndex", "claim_role_hint", "index_matrix_roles"]

_Scope = tuple[str, str]


@dataclass(frozen=True, slots=True)
class MatrixRoleIndex:
    """Matrix facts that decide who may attack a scope and which claims describe it."""

    deny_roles_by_key: dict[_Scope, tuple[str, ...]]
    restricted_roles_by_claim: dict[str, tuple[str, ...]]
    claims_by_scope: dict[_Scope, tuple[str, ...]]
    numeric_scopes: frozenset[_Scope]
    unconditional_roles_by_key: dict[_Scope, tuple[str, ...]]
    public_scopes: frozenset[_Scope]


def _walk(predicates: object) -> Iterator[Mapping[str, Any]]:
    if not isinstance(predicates, (list, tuple)):
        return
    for pred in predicates:
        if not isinstance(pred, dict):
            continue
        yield pred
        for alt in pred.get("alternatives", ()):
            if isinstance(alt, dict):
                yield from _walk(alt.get("predicates"))


def _roles(predicates: object) -> list[str]:
    found: list[str] = []
    for pred in _walk(predicates):
        if pred.get("kind") == "roles_required":
            found.extend(r for r in pred.get("roles", ()) if isinstance(r, str))
    return list(dict.fromkeys(found))


def _scope_key(claim: Mapping[str, Any]) -> _Scope | None:
    scope = claim.get("scope")
    if not isinstance(scope, dict):
        return None
    res_id, action = scope.get("resource_id"), scope.get("action")
    if isinstance(res_id, str) and isinstance(action, str):
        return res_id, action
    return None


def _index_allow(
    key: _Scope,
    predicates: object,
    roles: list[str],
    *,
    unconditional: dict[_Scope, list[str]],
    public: set[_Scope],
) -> None:
    kinds = [p.get("kind") for p in _walk(predicates)]
    facts = [p for p in _walk(predicates) if p.get("kind") == "fact_equals"]
    if any(p.get("fact") == "response_is_public" and p.get("expected") is True for p in facts):
        public.add(key)
    if roles and all(kind == "roles_required" for kind in kinds):
        bucket = unconditional.setdefault(key, [])
        bucket.extend(r for r in roles if r not in bucket)


_HINT_KEYS = {
    "deny": "denied_roles",
    "allow_only": "only_these_roles_may",
    "allow": "granted_roles",
}


def claim_role_hint(claim: Mapping[str, Any]) -> dict[str, list[str]]:
    """Name the roles a claim forbids, restricts to or grants, for the scenario prompt."""
    key = _HINT_KEYS.get(str(claim.get("effect")))
    roles = _roles(claim.get("predicates", ()))
    return {key: roles} if key and roles else {}


def index_matrix_roles(matrix: Mapping[str, Any] | None) -> MatrixRoleIndex:
    """Index deny roles, closed-set roles, claims per scope and scopes with numeric limits."""
    deny: dict[_Scope, list[str]] = {}
    restricted: dict[str, tuple[str, ...]] = {}
    by_scope: dict[_Scope, list[str]] = {}
    numeric: set[_Scope] = set()
    unconditional: dict[_Scope, list[str]] = {}
    public: set[_Scope] = set()
    for claim in (matrix or {}).get("claims", ()):
        if not isinstance(claim, dict):
            continue
        key, cid = _scope_key(claim), claim.get("claim_id")
        if key is None or not isinstance(cid, str):
            continue
        by_scope.setdefault(key, []).append(cid)
        predicates = claim.get("predicates", ())
        roles = _roles(predicates)
        if claim.get("effect") == "deny":
            bucket = deny.setdefault(key, [])
            bucket.extend(r for r in roles if r not in bucket)
        elif claim.get("effect") == "allow_only" and roles:
            restricted[cid] = tuple(roles)
        if any(p.get("kind") == "quantity_compare" for p in _walk(predicates)):
            numeric.add(key)
        if claim.get("effect") == "allow":
            _index_allow(key, predicates, roles, unconditional=unconditional, public=public)
    return MatrixRoleIndex(
        deny_roles_by_key={k: tuple(v) for k, v in deny.items()},
        restricted_roles_by_claim=restricted,
        claims_by_scope={k: tuple(v) for k, v in by_scope.items()},
        numeric_scopes=frozenset(numeric),
        unconditional_roles_by_key={k: tuple(v) for k, v in unconditional.items()},
        public_scopes=frozenset(public),
    )
