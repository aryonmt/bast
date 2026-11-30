"""Prefixing, per-card validation/isolation, referential checks, and coverage normalization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from bast_agent.domain.business_model import (
    BlockCoverage,
    ExplicitPrinciple,
    SectionExtractionPayload,
    UnresolvedItem,
)
from bast_agent.domain.cards import (
    ConditionGroup,
    DataScopePermissionCard,
    NumericLimitCard,
    OperationConstraintCard,
    OwnerRelationCondition,
    OwnershipCard,
    RoleInCondition,
    RolePermissionCard,
    RuleCard,
    SensitiveOperationCard,
    StateInCondition,
    WorkflowTransitionCard,
)

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    """Sanitized payload plus per-card or reference validation errors."""

    payload: SectionExtractionPayload
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _RefIndex:
    """Lookup tables of defined local_ids within one section payload."""

    entities: set[str]
    roles: set[str]
    field_entity: dict[str, str]
    cards: set[str]


def _check_conditions(card_id: str, group: ConditionGroup, idx: _RefIndex) -> list[str]:
    errs: list[str] = []
    for item in group.items:
        if isinstance(item, (StateInCondition, OwnerRelationCondition)):
            if item.resource_ref not in idx.entities:
                errs.append(f"Card {card_id} condition unknown entity {item.resource_ref}")
        elif isinstance(item, RoleInCondition):
            bad_roles = [r for r in item.actor_roles if r not in idx.roles]
            if bad_roles:
                errs.append(f"Card {card_id} condition unknown roles {bad_roles}")
    return errs


def _check_field_owner(cid: str, fref: str, expected_entity: str, idx: _RefIndex) -> list[str]:
    owner = idx.field_entity.get(fref)
    if owner is None:
        return [f"Card {cid} unknown field {fref}"]
    if owner != expected_entity:
        return [f"Card {cid} field {fref} belongs to {owner}, not {expected_entity}"]
    return []


def _check_permission_refs(
    card: RolePermissionCard | DataScopePermissionCard, idx: _RefIndex
) -> list[str]:
    cid = card.local_id
    errs = [f"Card {cid} unknown role {r}" for r in card.actor_roles if r not in idx.roles]
    if isinstance(card, RolePermissionCard):
        errs.extend(
            f"Card {cid} unknown entity {a.resource_ref}"
            for a in card.business_actions
            if a.resource_ref not in idx.entities
        )
        errs.extend(_check_conditions(cid, card.conditions, idx))
        return errs
    if card.resource_ref not in idx.entities:
        errs.append(f"Card {cid} unknown entity {card.resource_ref}")
    for fref in card.fields.field_refs:
        errs.extend(_check_field_owner(cid, fref, card.resource_ref, idx))
    return errs


def _check_constraint_or_limit_refs(
    card: OperationConstraintCard | NumericLimitCard, idx: _RefIndex
) -> list[str]:
    cid = card.local_id
    errs = [
        f"Card {cid} unknown rule_ref {r}" for r in card.applies_to_rule_refs if r not in idx.cards
    ]
    if isinstance(card, OperationConstraintCard):
        if card.business_action and card.business_action.resource_ref not in idx.entities:
            errs.append(f"Card {cid} unknown entity {card.business_action.resource_ref}")
        errs.extend(_check_conditions(cid, card.conditions, idx))
        return errs
    tgt = card.target
    if tgt.resource_ref not in idx.entities:
        errs.append(f"Card {cid} unknown entity {tgt.resource_ref}")
    if tgt.field_ref is not None:
        errs.extend(_check_field_owner(cid, tgt.field_ref, tgt.resource_ref, idx))
    return errs


def _check_card_refs(card: RuleCard, idx: _RefIndex) -> list[str]:
    """Return referential integrity errors for one card within a single section payload."""
    if isinstance(card, (RolePermissionCard, DataScopePermissionCard)):
        return _check_permission_refs(card, idx)
    if isinstance(card, (OperationConstraintCard, NumericLimitCard)):
        return _check_constraint_or_limit_refs(card, idx)
    cid = card.local_id
    errs: list[str] = []
    if isinstance(card, OwnershipCard):
        if card.resource_ref not in idx.entities:
            errs.append(f"Card {cid} unknown entity {card.resource_ref}")
        fref = card.owner_relation.owner_field_ref
        if fref is not None and fref not in idx.field_entity:
            errs.append(f"Card {cid} unknown owner_field_ref {fref}")
    elif isinstance(card, WorkflowTransitionCard):
        if card.resource_ref not in idx.entities:
            errs.append(f"Card {cid} unknown entity {card.resource_ref}")
        errs.extend(f"Card {cid} unknown role {r}" for r in card.actor_roles if r not in idx.roles)
        errs.extend(_check_conditions(cid, card.conditions, idx))
    elif isinstance(card, SensitiveOperationCard):  # noqa: SIM102 - nested check reads clearer
        if card.business_action.resource_ref not in idx.entities:
            errs.append(f"Card {cid} unknown entity {card.business_action.resource_ref}")
    return errs


def validate_section_references(payload: SectionExtractionPayload) -> list[str]:
    """Check that all entity, role, field, and rule references inside one section exist.

    Used as a ``post_validate`` hook in Pass 1 so fabricated IDs (such as ``role_unknown``)
    or entity/field mismatches trigger an automatic retry with exact feedback.
    """
    idx = _RefIndex(
        entities={e.local_id for e in payload.entities},
        roles={r.local_id for r in payload.business_roles},
        field_entity={f.local_id: f.entity_ref for f in payload.business_fields},
        cards={c.local_id for c in payload.cards},
    )
    errors = [
        f"Field {f.local_id} references unknown entity {f.entity_ref}"
        for f in payload.business_fields
        if f.entity_ref not in idx.entities
    ]
    for card in payload.cards:
        errors.extend(_check_card_refs(card, idx))

    valid_subjects = idx.entities | idx.roles | set(idx.field_entity)
    for principle in payload.explicit_principles:
        pid = principle.local_id
        if principle.statement.subject_ref not in valid_subjects:
            errors.append(f"Principle {pid} unknown subject_ref {principle.statement.subject_ref}")
        if principle.scope.resource_ref not in idx.entities:
            errors.append(f"Principle {pid} unknown resource_ref {principle.scope.resource_ref}")
        bad_actors = [r for r in principle.scope.actor_refs if r not in idx.roles]
        if bad_actors:
            errors.append(f"Principle {pid} unknown actor_refs {bad_actors}")
    return errors


def _check_card_blocks(card: RuleCard, allowed_blocks: set[str]) -> str | None:
    bad = [bid for bid in card.source_blocks if bid not in allowed_blocks]
    if bad:
        return f"Card {card.local_id} references unknown block_ids: {bad}"
    return None


def _validate_cards(
    cards: list[RuleCard],
    allowed_blocks: set[str],
    section_id: str | None,
) -> tuple[list[RuleCard], list[UnresolvedItem], list[str]]:
    valid: list[RuleCard] = []
    unresolved: list[UnresolvedItem] = []
    errors: list[str] = []
    seen: set[str] = set()
    for card in cards:
        err = _check_card_blocks(card, allowed_blocks)
        if err is not None:
            errors.append(err)
            unresolved.append(
                UnresolvedItem(
                    block_ids=[b for b in card.source_blocks if b in allowed_blocks],
                    section_id=section_id,
                    reason_code="EXTRACTION_FAILED",
                    reason=err,
                )
            )
        elif card.local_id in seen:
            errors.append(f"Duplicate card local_id rejected: {card.local_id}")
        else:
            seen.add(card.local_id)
            valid.append(card)
    return valid, unresolved, errors


def _validate_principles(
    principles: list[ExplicitPrinciple],
    allowed_blocks: set[str],
) -> tuple[list[ExplicitPrinciple], list[str]]:
    valid: list[ExplicitPrinciple] = []
    errors: list[str] = []
    seen: set[str] = set()
    for principle in principles:
        bad = [b for b in principle.source_blocks if b not in allowed_blocks]
        if bad or principle.local_id in seen:
            errors.append(f"Explicit principle {principle.local_id} rejected (bad blocks/dup)")
        else:
            seen.add(principle.local_id)
            valid.append(principle)
    return valid, errors


def _states_rule(cov: BlockCoverage | None) -> bool:
    """True when the model said this block carries a rule and named what cites it."""
    if cov is None or cov.disposition != "has_rules":
        return False
    return bool(cov.rule_refs or cov.principle_refs)


def _normalize_coverage(
    coverage: list[BlockCoverage],
    blocks: list[Block],
    rule_ids: set[str],
    principle_ids: set[str],
) -> tuple[list[BlockCoverage], list[str]]:
    allowed = {b.id for b in blocks}
    errors: list[str] = []
    by_block: dict[str, BlockCoverage] = {}
    for cov in coverage:
        if cov.block_id not in allowed:
            errors.append(f"Coverage entry for unknown block_id ignored: {cov.block_id}")
            continue
        review = "pending" if cov.disposition == "non_security" else "not_required"
        by_block[cov.block_id] = cov.model_copy(
            update={
                "rule_refs": [r for r in cov.rule_refs if r in rule_ids],
                "principle_refs": [p for p in cov.principle_refs if p in principle_ids],
                "semantic_review": review,
            }
        )
    result: list[BlockCoverage] = []
    for block in blocks:
        kept = by_block.get(block.id)
        if block.structural and not _states_rule(kept):
            result.append(BlockCoverage(block_id=block.id, disposition="context_only"))
        elif block.id in by_block:
            result.append(by_block[block.id])
        else:
            errors.append(f"Missing coverage for block {block.id}; marked unresolved")
            result.append(
                BlockCoverage(
                    block_id=block.id,
                    disposition="unresolved",
                    reason_code="EXTRACTION_FAILED",
                    reason="پوشش این بند در خروجی مدل ثبت نشد.",
                )
            )
    return result, errors


def normalize_and_validate_payload(
    payload: SectionExtractionPayload,
    blocks: list[Block],
    *,
    section_id: str | None = None,
) -> ValidationOutcome:
    """Isolate invalid cards and principles, and guarantee a complete ``block_coverage``."""
    allowed = {b.id for b in blocks}
    cards, card_unresolved, card_errors = _validate_cards(payload.cards, allowed, section_id)
    principles, principle_errors = _validate_principles(payload.explicit_principles, allowed)
    coverage, coverage_errors = _normalize_coverage(
        payload.block_coverage,
        blocks,
        {c.local_id for c in cards},
        {p.local_id for p in principles},
    )
    clean = SectionExtractionPayload(
        entities=list(payload.entities),
        business_roles=list(payload.business_roles),
        business_fields=list(payload.business_fields),
        cards=cards,
        explicit_principles=principles,
        block_coverage=coverage,
        unresolved_items=list(payload.unresolved_items) + card_unresolved,
    )
    errors = [*card_errors, *principle_errors, *coverage_errors]
    return ValidationOutcome(payload=clean, errors=tuple(errors))
