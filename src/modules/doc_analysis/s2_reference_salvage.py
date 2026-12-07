"""Keep the valid part of a Pass 1 answer when some items reference ids that do not exist.

A bad card or principle used to reject the whole section. Now only the items that fail are
dropped, and each drop is reported. A block whose only rule was dropped is marked unresolved, so
the targeted retry sees it again instead of the rule vanishing under a ``has_rules`` disposition.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from src.modules.doc_analysis.s2_validation import validate_section_references

if TYPE_CHECKING:
    from src.domain.business_model import BlockCoverage, SectionExtractionPayload

_ITEM_ERROR = re.compile(r"^(Card|Principle|Field) (\S+)")
_MAX_ROUNDS = 4
_DROPPED_RULE_REASON = (
    "قاعده حذف شد چون ارجاع‌هایش حل نشد؛ باید به‌صورت text_only دوباره استخراج شود."
)


def drop_invalid_references(
    payload: SectionExtractionPayload,
) -> tuple[SectionExtractionPayload, list[str]]:
    """Drop the cards, principles and fields whose references do not resolve, and say why."""
    messages: list[str] = []
    dropped_cards: set[str] = set()
    for _ in range(_MAX_ROUNDS):
        errors = validate_section_references(payload)
        bad: dict[str, set[str]] = {}
        for error in errors:
            match = _ITEM_ERROR.match(error)
            if match:
                bad.setdefault(match.group(1), set()).add(match.group(2))
                messages.append(f"dropped: {error}")
        if not bad:
            break
        dropped_cards |= bad.get("Card", set())
        payload = payload.model_copy(
            update={
                "cards": [c for c in payload.cards if c.local_id not in bad.get("Card", set())],
                "explicit_principles": [
                    p
                    for p in payload.explicit_principles
                    if p.local_id not in bad.get("Principle", set())
                ],
                "business_fields": [
                    f for f in payload.business_fields if f.local_id not in bad.get("Field", set())
                ],
            }
        )
    if dropped_cards:
        payload = _mark_blocks_of_dropped_cards(payload, dropped_cards)
    return payload, messages


def _unresolved_if_lost(
    entry: BlockCoverage,
    blocks: set[str],
    cited: set[str],
) -> BlockCoverage:
    """Turn one ``has_rules`` entry into ``unresolved`` when its rule was lost and none cites it."""
    if (
        entry.block_id in blocks
        and entry.disposition == "has_rules"
        and entry.block_id not in cited
    ):
        return entry.model_copy(
            update={
                "disposition": "unresolved",
                "rule_refs": [],
                "principle_refs": [],
                "reason_code": "EXTRACTION_FAILED",
                "reason": _DROPPED_RULE_REASON,
            }
        )
    return entry


def mark_blocks_with_lost_rules(
    payload: SectionExtractionPayload,
    blocks: set[str],
) -> SectionExtractionPayload:
    """Mark ``has_rules`` blocks as unresolved when their rule was dropped and nothing cites them.

    Args:
        payload: The section answer after schema validation.
        blocks: Source blocks of the items that schema validation dropped.

    Returns:
        The payload, with those blocks turned into ``unresolved`` so the targeted retry sees them.
    """
    if not blocks:
        return payload
    cited = {b for card in payload.cards for b in card.source_blocks}
    cited |= {b for p in payload.explicit_principles for b in p.source_blocks}
    coverage = [_unresolved_if_lost(entry, blocks, cited) for entry in payload.block_coverage]
    return payload.model_copy(update={"block_coverage": coverage})


def _mark_blocks_of_dropped_cards(
    payload: SectionExtractionPayload,
    dropped_cards: set[str],
) -> SectionExtractionPayload:
    """Turn ``has_rules`` blocks that lost every rule into ``unresolved`` blocks."""
    kept = {c.local_id for c in payload.cards}
    coverage: list[BlockCoverage] = []
    for cov in payload.block_coverage:
        refs = set(cov.rule_refs)
        if cov.disposition == "has_rules" and refs & dropped_cards and not refs & kept:
            coverage.append(
                cov.model_copy(
                    update={
                        "disposition": "unresolved",
                        "rule_refs": [],
                        "reason_code": "EXTRACTION_FAILED",
                        "reason": _DROPPED_RULE_REASON,
                    }
                )
            )
        else:
            kept_refs = [r for r in cov.rule_refs if r in kept]
            coverage.append(cov.model_copy(update={"rule_refs": kept_refs}))
    return payload.model_copy(update={"block_coverage": coverage})
