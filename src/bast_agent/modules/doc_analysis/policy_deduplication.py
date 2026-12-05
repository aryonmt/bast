"""Canonical duplicates and table summaries in the policy matrix."""

import re
from collections import defaultdict
from collections.abc import Sequence

from bast_agent.domain.blocks import Block
from bast_agent.domain.policy import AnyOf, FactEquals, PolicyClaim, Predicate, RolesRequired


def _predicate_key(predicate: Predicate) -> object:
    if isinstance(predicate, RolesRequired):
        return predicate.kind, predicate.mode, frozenset(predicate.roles)
    if isinstance(predicate, AnyOf):
        return predicate.kind, frozenset(
            frozenset(_predicate_key(atom) for atom in group.predicates)
            for group in predicate.alternatives
        )
    if isinstance(predicate, FactEquals):
        # Python considers True and 1 equal. The policy evaluator distinguishes them.
        return predicate.kind, predicate.fact, type(predicate.expected), predicate.expected
    return predicate


def claim_key(policy: PolicyClaim) -> tuple[object, ...]:
    """Identify equivalent policies without considering their citations."""
    closed = policy.closed_roles
    return (
        policy.scope,
        policy.effect,
        frozenset(policy.field_ids),
        frozenset(_predicate_key(predicate) for predicate in policy.predicates),
        (frozenset(closed.universe), frozenset(closed.allowed)) if closed else None,
    )


def superseded_table_grants(
    claims: Sequence[PolicyClaim],
    blocks: Sequence[Block],
) -> set[str]:
    """Find table summaries superseded by a narrower explicit permission."""
    tables = {block.id for block in blocks if block.type == "table_row"}
    texts = {block.id: block.text for block in blocks if block.type != "table_row"}
    explicit: dict[tuple[object, ...], list[frozenset[object]]] = defaultdict(list)
    summaries = []
    for policy in claims:
        if policy.effect != "allow":
            continue
        key = (
            policy.scope,
            frozenset(policy.field_ids),
            policy.closed_roles,
            frozenset(_predicate_key(p) for p in policy.predicates if isinstance(p, RolesRequired)),
        )
        predicates = frozenset(_predicate_key(p) for p in policy.predicates)
        if all(ref.block_id in tables for ref in policy.evidence):
            summaries.append((policy.claim_id, key, predicates))
        elif not any(isinstance(p, AnyOf) for p in policy.predicates) and any(
            re.search(r"\bفقط\b", texts.get(ref.block_id, "")[ref.start : ref.end])
            for ref in policy.evidence
        ):
            explicit[key].append(predicates)
    return {
        claim_id
        for claim_id, key, predicates in summaries
        if any(predicates < narrower for narrower in explicit.get(key, ()))
    }
