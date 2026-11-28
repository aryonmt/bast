"""Prefixing, per-card validation/isolation, and coverage normalization for stage 2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from bast_agent.domain.business_model import (
    BlockCoverage,
    ExplicitPrinciple,
    SectionExtractionPayload,
    UnresolvedItem,
)

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block
    from bast_agent.domain.cards import (
        RuleCard,
    )


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    """Sanitized payload plus per-card or reference validation errors."""

    payload: SectionExtractionPayload
    errors: tuple[str, ...]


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
        if block.id in by_block:
            result.append(by_block[block.id])
        elif block.structural:
            result.append(BlockCoverage(block_id=block.id, disposition="context_only"))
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
    """Isolate invalid cards and principles, and guarantee a complete ``block_coverage``.

    Args:
        payload: Raw payload returned by the model.
        blocks: The blocks this payload was extracted from.
        section_id: Batch id recorded on unresolved items, when known.

    Returns:
        The clean payload and every validation error found.
    """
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
