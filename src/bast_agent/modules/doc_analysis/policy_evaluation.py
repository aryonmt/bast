"""Evaluate documented permissions on offline facts, with three-valued conditions."""

from __future__ import annotations

import operator
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from bast_agent.domain.policy import AnyOf, FactEquals, PolicyDecision, Quantity, RolesRequired
from bast_agent.kernel.hashing import sha256_hex

if TYPE_CHECKING:
    from collections.abc import Iterable

    from bast_agent.domain.blocks import DocumentBlocks
    from bast_agent.domain.document_review import EvidenceSpan
    from bast_agent.domain.policy import (
        ClosedRoles,
        Effect,
        PolicyClaim,
        PolicyProjection,
        PolicyQuery,
        PolicyScope,
        PolicyUncertainty,
        Predicate,
        PredicateAtom,
    )

_COMPARE = {
    "lt": operator.lt,
    "lte": operator.le,
    "eq": operator.eq,
    "gte": operator.ge,
    "gt": operator.gt,
}
_ROLES = "actor_roles"
type Truth = bool | None


def _check_atom(predicate: PredicateAtom, query: PolicyQuery) -> tuple[Truth, str]:
    if isinstance(predicate, RolesRequired):
        if query.actor_roles is None:
            return None, _ROLES
        held = set(query.actor_roles)
        required = set(predicate.roles)
        matched = bool(held & required) if predicate.mode == "any" else required <= held
        return matched, _ROLES
    value = query.facts.get(predicate.fact)
    if isinstance(predicate, FactEquals):
        result = value == predicate.expected if type(value) is type(predicate.expected) else None
        return result, predicate.fact
    if not isinstance(value, Quantity) or value.unit != predicate.threshold.unit:
        return None, predicate.fact
    compare = _COMPARE[predicate.operator]
    return compare(value.value, predicate.threshold.value), predicate.fact


def _check(predicate: Predicate, query: PolicyQuery) -> tuple[Truth, frozenset[str]]:
    if not isinstance(predicate, AnyOf):
        truth, fact = _check_atom(predicate, query)
        return truth, frozenset({fact}) if truth is None else frozenset()
    missing: set[str] = set()
    for group in predicate.alternatives:
        checked = [_check_atom(atom, query) for atom in group.predicates]
        if any(truth is False for truth, _ in checked):
            continue
        pending = {fact for truth, fact in checked if truth is None}
        if not pending:
            return True, frozenset()
        missing.update(pending)
    return (None, frozenset(missing)) if missing else (False, frozenset())


@dataclass(frozen=True, slots=True)
class _Match:
    claim: PolicyClaim
    effect: Effect
    missing: frozenset[str]
    implicit: bool = False
    prerequisite: bool = False


def _matches(claim: PolicyClaim, query: PolicyQuery) -> tuple[_Match, ...]:
    closed = claim.closed_roles
    predicates = claim.predicates
    if closed is not None:
        allowed = set(closed.allowed)
        # The closed role axis already tests membership, including exclusions.
        predicates = tuple(
            predicate
            for predicate in predicates
            if not (
                isinstance(predicate, RolesRequired)
                and predicate.mode == "any"
                and set(predicate.roles) == allowed
            )
        )
    checked = [_check(predicate, query) for predicate in predicates]
    missing = frozenset(fact for _, facts in checked for fact in facts)
    failed = any(truth is False for truth, _ in checked)
    effect = claim.effect
    match effect:
        case "require" | "allow_only":
            return _conditional_matches(claim, failed=failed, missing=missing)
    if failed:
        return ()
    if closed is None:
        return (_Match(claim, effect, missing),)
    return _closed_matches(claim, closed, query, missing)


def _conditional_matches(
    claim: PolicyClaim, *, failed: bool, missing: frozenset[str]
) -> tuple[_Match, ...]:
    if claim.effect == "require":
        if failed:
            return (_Match(claim, "deny", frozenset(), prerequisite=True),)
        return (_Match(claim, "deny", missing, prerequisite=True),) if missing else ()
    if failed:
        return (_Match(claim, "deny", frozenset(), implicit=True),)
    if missing:
        return (_Match(claim, "allow", missing), _Match(claim, "deny", missing, implicit=True))
    return (_Match(claim, "allow", frozenset()),)


def _closed_matches(
    claim: PolicyClaim, closed: ClosedRoles, query: PolicyQuery, missing: frozenset[str]
) -> tuple[_Match, ...]:
    if query.actor_roles is None:
        needed = missing | {_ROLES}
        return (_Match(claim, "allow", needed), _Match(claim, "deny", needed, implicit=True))
    roles = set(query.actor_roles)
    if roles.intersection(closed.allowed):
        return (_Match(claim, "allow", missing),)
    if roles and roles.issubset(closed.universe):
        return (_Match(claim, "deny", missing, implicit=True),)
    return ()


def _support(matches: Iterable[_Match]) -> tuple[PolicyClaim, ...]:
    unique = {match.claim.claim_id: match.claim for match in matches}
    return tuple(unique[claim_id] for claim_id in sorted(unique))


def _combine(matches: list[_Match]) -> PolicyDecision:
    definite = [match for match in matches if not match.missing]
    blockers = [match for match in definite if match.prerequisite]
    if blockers:
        return PolicyDecision(
            value="deny", reason="violated_precondition", claims=_support(blockers)
        )
    explicit = [match for match in definite if not match.implicit]
    effects = {match.effect for match in explicit}
    if effects == {"allow", "deny"}:
        return PolicyDecision(value="unknown", reason="conflict", claims=_support(explicit))
    best = explicit or definite
    if not best:
        return _missing(matches)

    effect = best[0].effect
    competing = [
        match
        for match in matches
        if match.missing and match.effect != effect and not match.implicit
    ]
    if competing:
        return _missing([*best, *competing])
    if effect == "allow":
        return PolicyDecision(value="allow", reason="explicit_allow", claims=_support(best))
    return PolicyDecision(
        value="deny",
        reason=_deny_reason(best, explicit=bool(explicit)),
        claims=_support(best),
    )


def _deny_reason(matches: list[_Match], *, explicit: bool) -> str:
    if explicit:
        return "explicit_deny"
    if any(match.claim.effect == "allow_only" for match in matches):
        return "exclusive_condition_not_met"
    return "closed_role_exclusion"


def _missing(matches: list[_Match]) -> PolicyDecision:
    facts = tuple(sorted({fact for match in matches for fact in match.missing}))
    return PolicyDecision(
        value="unknown",
        reason="missing_facts",
        claims=_support(matches),
        missing_facts=facts,
    )


def _verify_evidence(
    evidence: tuple[EvidenceSpan, ...], block_index: dict[str, tuple[str, int]]
) -> None:
    for span in evidence:
        block = block_index.get(span.block_id)
        if (
            block is None
            or span.evidence_hash != block[0]
            or not 0 <= span.start < span.end <= block[1]
        ):
            msg = "Policy record has unresolvable evidence"
            raise ValueError(msg)


class PermissionPolicy:
    """Sparse index of review-approved policy assertions for offline evaluation."""

    @classmethod
    def from_projection(
        cls, projection: PolicyProjection, *, source: DocumentBlocks
    ) -> PermissionPolicy:
        """Create an evaluator while preserving all projection readiness limits."""
        return cls(
            projection.claims,
            source=source,
            uncertainties=projection.uncertainties,
            global_incomplete=projection.global_incomplete,
        )

    def __init__(
        self,
        claims: Iterable[PolicyClaim],
        *,
        source: DocumentBlocks,
        uncertainties: Iterable[PolicyUncertainty] = (),
        global_incomplete: bool = False,
    ) -> None:
        """Validate citations against source, then index the active policy records."""
        block_index = {
            block.id: (f"sha256:{sha256_hex(block.text)}", len(block.text))
            for block in source.blocks
        }
        if len(block_index) != len(source.blocks):
            msg = "Policy source contains duplicate block IDs"
            raise ValueError(msg)
        self._index: dict[PolicyScope, list[PolicyClaim]] = defaultdict(list)
        self._global_incomplete = global_incomplete
        self._uncertainties: dict[PolicyScope | None, list[PolicyUncertainty]] = defaultdict(list)
        seen: set[str] = set()
        for claim in claims:
            if claim.claim_id in seen:
                msg = "Multiple active records for one policy claim"
                raise ValueError(msg)
            _verify_evidence(claim.evidence, block_index)
            seen.add(claim.claim_id)
            if claim.field_ids:
                for field_id in claim.field_ids:
                    scope = claim.scope.model_copy(update={"field_id": field_id})
                    self._index[scope].append(claim)
            else:
                self._index[claim.scope].append(claim)
        for uncertainty in uncertainties:
            _verify_evidence(uncertainty.evidence, block_index)
            self._uncertainties[uncertainty.scope].append(uncertainty)

    def decide(self, query: PolicyQuery) -> PolicyDecision:
        """Evaluate an operation or field without treating missing information as denial."""
        claims = self._index.get(query.scope, [])
        matches = [match for claim in claims for match in _matches(claim, query)]
        if self._global_incomplete:
            return PolicyDecision(
                value="unknown", reason="incomplete_source_review", claims=_support(matches)
            )
        family = query.scope.model_copy(update={"field_id": None})
        scopes = dict.fromkeys((None, family, query.scope))
        uncertainty = tuple(item for scope in scopes for item in self._uncertainties.get(scope, []))
        if uncertainty:
            return PolicyDecision(
                value="unknown",
                reason="unresolved_policy",
                claims=_support(matches),
                missing_facts=tuple(sorted({fact for match in matches for fact in match.missing})),
                uncertainties=uncertainty,
            )
        if not matches:
            return PolicyDecision(
                value="unknown",
                reason="no_applicable_rule" if claims else "no_documented_rule",
            )
        return _combine(matches)
