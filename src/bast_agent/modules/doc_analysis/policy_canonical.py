"""Canonical symbol resolution and validation for policy drafts."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from bast_agent.domain.claim_review import PolicyDraftItem
from bast_agent.domain.policy import (
    AnyOf,
    FactEquals,
    PolicyClaim,
    Predicate,
    PredicateAtom,
    PredicateGroup,
    RolesRequired,
)
from bast_agent.domain.semantic_model import SourceReviewAudit
from bast_agent.domain.symbol_inventory import SymbolOccurrence

_ACTION = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
_ACTION_ALIASES = {
    "view": "read",
    "find": "read",
    "access": "read",
    "view_list": "list",
    "display": "list",
    "edit": "update",
    "modify": "update",
    "verify": "approve",
}


def canonical_action(action: str) -> str | None:
    """Resolve unambiguous aliases and reject actions without a usable operation ID."""
    identifier = "_".join(action.lower().replace("-", " ").split())
    if not _ACTION.fullmatch(identifier) or "_or_" in identifier:
        return None
    return _ACTION_ALIASES.get(identifier, identifier)


def _norm(text: str) -> str:
    return " ".join(text.replace("\u200c", " ").replace("ٔ", "").strip().lower().split())


@dataclass(frozen=True, slots=True)
class CanonicalVocabulary:
    """Canonical Stage 2 IDs and unambiguous alias maps for policy drafting."""

    entity_ids: frozenset[str] = frozenset()
    role_ids: frozenset[str] = frozenset()
    field_ids: frozenset[str] = frozenset()
    entity_aliases: Mapping[str, str] = field(default_factory=dict)
    role_aliases: Mapping[str, str] = field(default_factory=dict)
    field_aliases: Mapping[str, str] = field(default_factory=dict)


def _alias_map(items: Sequence[SymbolOccurrence]) -> dict[str, str]:
    buckets: dict[str, set[str]] = {}
    for s in items:
        cid = s.local_id or s.candidate_id
        for label in (s.name, *s.aliases):
            key = _norm(label)
            if key:
                buckets.setdefault(key, set()).add(cid)
    return {k: next(iter(v)) for k, v in buckets.items() if len(v) == 1}


def build_canonical_vocabulary(symbols: Sequence[SymbolOccurrence]) -> CanonicalVocabulary:
    """Build canonical ID sets and unambiguous alias lookups from Stage 2 symbols."""
    entities = [s for s in symbols if s.kind == "entities"]
    roles = [s for s in symbols if s.kind == "business_roles"]
    fields = [s for s in symbols if s.kind == "business_fields"]
    return CanonicalVocabulary(
        entity_ids=frozenset(s.local_id or s.candidate_id for s in entities),
        role_ids=frozenset(s.local_id or s.candidate_id for s in roles),
        field_ids=frozenset(s.local_id or s.candidate_id for s in fields),
        entity_aliases=_alias_map(entities),
        role_aliases=_alias_map(roles),
        field_aliases=_alias_map(fields),
    )


def resolve_id(raw: str, valid_ids: frozenset[str], aliases: Mapping[str, str]) -> str | None:
    """Resolve an ID directly or via an unambiguous canonical alias."""
    if not valid_ids:
        return raw
    if raw in valid_ids:
        return raw
    return aliases.get(_norm(raw))


def _policy_roles(predicates: Sequence[Predicate]) -> list[str]:
    found: list[str] = []
    for p in predicates:
        if isinstance(p, RolesRequired):
            found.extend(p.roles)
        elif isinstance(p, AnyOf):
            for grp in p.alternatives:
                found.extend(_policy_roles(grp.predicates))
    return found


def is_canonical_policy(policy: PolicyClaim, vocab: CanonicalVocabulary) -> bool:
    """Return True iff every referenced ID is canonical and the policy is not an empty allow."""
    if (
        canonical_action(policy.scope.action) != policy.scope.action
        or (policy.effect == "allow" and not (policy.predicates or policy.closed_roles))
        or any(isinstance(p, FactEquals) and p.fact == "status" for p in policy.predicates)
    ):
        return False
    fields = policy.field_ids
    if policy.scope.field_id:
        fields = (*fields, policy.scope.field_id)
    roles = set(_policy_roles(policy.predicates))
    if policy.closed_roles is not None:
        roles.update(policy.closed_roles.universe)
    return (
        (not vocab.entity_ids or policy.scope.resource_id in vocab.entity_ids)
        and (not vocab.field_ids or vocab.field_ids.issuperset(fields))
        and (not vocab.role_ids or vocab.role_ids.issuperset(roles))
    )


def _resolve_ids(
    labels: Sequence[str], ids: frozenset[str], aliases: Mapping[str, str]
) -> tuple[str, ...] | None:
    resolved: dict[str, None] = {}
    for label in labels:
        identifier = resolve_id(label, ids, aliases)
        if identifier is None:
            return None
        resolved[identifier] = None
    return tuple(resolved)


def _resolve_alternatives(
    groups: Sequence[PredicateGroup], vocab: CanonicalVocabulary
) -> tuple[PredicateGroup, ...] | None:
    alternatives = []
    for group in groups:
        atoms: list[PredicateAtom] = []
        for predicate in group.predicates:
            if isinstance(predicate, RolesRequired):
                roles = _resolve_ids(predicate.roles, vocab.role_ids, vocab.role_aliases)
                if roles is None:
                    return None
                atoms.append(predicate.model_copy(update={"roles": roles}))
            else:
                atoms.append(predicate)
        alternatives.append(PredicateGroup(predicates=tuple(atoms)))
    return tuple(alternatives)


def canonicalize_draft_item(
    item: PolicyDraftItem, vocab: CanonicalVocabulary
) -> PolicyDraftItem | None:
    """Map aliases to canonical Stage 2 IDs; reject drafts with unresolvable IDs."""
    action = canonical_action(item.action)
    res_id = resolve_id(item.resource_id, vocab.entity_ids, vocab.entity_aliases)
    if action is None or res_id is None:
        return None
    field_id = item.field_id
    if field_id is not None:
        field_id = resolve_id(field_id, vocab.field_ids, vocab.field_aliases)
        if field_id is None:
            return None
    field_ids = _resolve_ids(item.field_ids, vocab.field_ids, vocab.field_aliases)
    roles = _resolve_ids(item.roles, vocab.role_ids, vocab.role_aliases)
    role_universe = _resolve_ids(item.role_universe, vocab.role_ids, vocab.role_aliases)
    alternatives = _resolve_alternatives(item.alternatives, vocab)
    if field_ids is None or roles is None or role_universe is None or alternatives is None:
        return None
    facts = tuple(
        f.model_copy(update={"fact": "state"}) if f.fact == "status" else f for f in item.facts
    )
    return item.model_copy(
        update={
            "resource_id": res_id,
            "action": action,
            "field_id": field_id,
            "field_ids": field_ids,
            "roles": roles,
            "role_universe": role_universe,
            "facts": facts,
            "alternatives": alternatives,
        }
    )


def noncanonical_reviewable_ids(
    source: SourceReviewAudit, symbols: Sequence[SymbolOccurrence]
) -> frozenset[str]:
    """Return reviewable SR policy IDs that use non-canonical IDs or empty allow."""
    vocab = build_canonical_vocabulary(symbols)
    reviewable = set(source.reviewable_policy_ids)
    return frozenset(
        claim.claim_id
        for claim in source.source_snapshot.claims
        if claim.claim_id in reviewable
        and (claim.policy is None or not is_canonical_policy(claim.policy, vocab))
    )
