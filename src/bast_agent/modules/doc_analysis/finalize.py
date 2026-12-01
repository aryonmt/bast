"""Deterministic clean-up of a stage 2 payload: block references, duplicates and role conditions.

The model fills ``rule_refs`` and ``principle_refs`` of ``block_coverage`` unreliably, and merges
leave repeated ids behind. Everything here follows from the cards and principles themselves, so
code derives it instead of asking the model again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.modules.doc_analysis.consolidation import _normal_name

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block
    from bast_agent.domain.business_model import BlockCoverage
    from bast_agent.domain.cards import ConditionGroup, RuleCard


def _dedupe(values: list[str]) -> list[str]:
    """Keep the first occurrence of every id, in order."""
    return list(dict.fromkeys(values))


def _citing_ids(
    payload: SectionExtractionPayload,
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Map each block to the cards and the principles that cite it."""
    by_rule: dict[str, list[str]] = {}
    by_principle: dict[str, list[str]] = {}
    for card in payload.cards:
        for block_id in card.source_blocks:
            by_rule.setdefault(block_id, []).append(card.local_id)
    for principle in payload.explicit_principles:
        for block_id in principle.source_blocks:
            by_principle.setdefault(block_id, []).append(principle.local_id)
    return by_rule, by_principle


def _sync_entry(
    entry: BlockCoverage,
    *,
    by_rule: dict[str, list[str]],
    by_principle: dict[str, list[str]],
    rule_ids: set[str],
    principle_ids: set[str],
) -> BlockCoverage:
    """Fill the references of one ``has_rules`` entry from the citations."""
    if entry.disposition != "has_rules":
        return entry
    rules = by_rule.get(entry.block_id, [])
    principles = by_principle.get(entry.block_id, [])
    rule_refs = _dedupe(rules + [r for r in entry.rule_refs if r in rule_ids])
    principle_refs = _dedupe(principles + [p for p in entry.principle_refs if p in principle_ids])
    return entry.model_copy(update={"rule_refs": rule_refs, "principle_refs": principle_refs})


def sync_block_refs(payload: SectionExtractionPayload) -> SectionExtractionPayload:
    """Fill ``rule_refs`` and ``principle_refs`` of every ``has_rules`` block from its citations."""
    rule_ids = {c.local_id for c in payload.cards}
    principle_ids = {p.local_id for p in payload.explicit_principles}
    by_rule, by_principle = _citing_ids(payload)
    coverage = [
        _sync_entry(
            entry,
            by_rule=by_rule,
            by_principle=by_principle,
            rule_ids=rule_ids,
            principle_ids=principle_ids,
        )
        for entry in payload.block_coverage
    ]
    return payload.model_copy(update={"block_coverage": coverage})


def _dedupe_conditions(group: ConditionGroup) -> ConditionGroup:
    items = [
        item.model_copy(update={"actor_roles": _dedupe(item.actor_roles)})
        if item.kind == "role_in"
        else item
        for item in group.items
    ]
    return group.model_copy(update={"items": items})


def _dedupe_card(card: Any) -> Any:  # noqa: ANN401 - any rule card type
    """Remove repeated ids from the reference lists of one card."""
    updates: dict[str, Any] = {}
    for name in ("actor_roles", "applies_to_rule_refs"):
        value = getattr(card, name, None)
        if value:
            updates[name] = _dedupe(value)
    conditions = getattr(card, "conditions", None)
    if conditions is not None:
        updates["conditions"] = _dedupe_conditions(conditions)
    return card.model_copy(update=updates) if updates else card


def dedupe_card_refs(payload: SectionExtractionPayload) -> SectionExtractionPayload:
    """Remove repeated role and rule ids from every card after merges rewrote them."""
    cards = [_dedupe_card(card) for card in payload.cards]
    return payload.model_copy(update={"cards": cards})


def _prune_aliases(items: list[Any]) -> list[Any]:
    """Keep each normalized alias once and only when it identifies one live item."""
    names = {_normal_name(item.name) for item in items}
    aliases_by_item = []
    owners: dict[str, set[str]] = {}
    for item in items:
        normalized: dict[str, str] = {}
        for alias in item.aliases:
            key = _normal_name(alias)
            if key and key not in names:
                normalized.setdefault(key, alias)
                owners.setdefault(key, set()).add(item.local_id)
        aliases_by_item.append(normalized)

    pruned = []
    for item, normalized in zip(items, aliases_by_item, strict=True):
        aliases = [alias for key, alias in normalized.items() if len(owners[key]) == 1]
        pruned.append(
            item.model_copy(update={"aliases": aliases}) if aliases != item.aliases else item
        )
    return pruned


def prune_colliding_aliases(payload: SectionExtractionPayload) -> SectionExtractionPayload:
    """Remove ambiguous or repeated aliases separately for entities and roles."""
    return payload.model_copy(
        update={
            "entities": _prune_aliases(payload.entities),
            "business_roles": _prune_aliases(payload.business_roles),
        }
    )


def strip_unknown_blocks(
    payload: SectionExtractionPayload,
    block_ids: set[str],
) -> tuple[SectionExtractionPayload, list[str]]:
    """Drop source-block ids that the document does not have from entities and roles.

    The model sometimes cites a block id that does not exist. An item keeps its valid citations,
    so one bad id does not reject the role or entity and, through it, every rule that uses it.
    Each removed id is reported. An item left with no valid citation keeps an empty list, and the
    structural check rejects it.

    Returns:
        The payload with the unknown ids removed, and one message per removed id.
    """
    messages: list[str] = []

    def clean(kind: str, item: Any) -> Any:  # noqa: ANN401 - any entity or role model
        """Keep valid source citations and report each citation that was removed."""
        kept = [b for b in item.source_blocks if b in block_ids]
        removed = [b for b in item.source_blocks if b not in block_ids]
        if not removed:
            return item
        messages.extend(f"{kind} {item.local_id} cites unknown block {b}; removed" for b in removed)
        return item.model_copy(update={"source_blocks": kept})

    cleaned = payload.model_copy(
        update={
            "entities": [clean("entity", e) for e in payload.entities],
            "business_roles": [clean("role", r) for r in payload.business_roles],
        }
    )
    return SectionExtractionPayload.model_validate(cleaned.model_dump(mode="json")), messages


def _mark_missing_review_reason(card: RuleCard) -> RuleCard:
    """Label an unannotated summary for human review without changing its representation."""
    if card.representation == "text_only" and not (card.review_flags or card.uncertainties):
        return card.model_copy(update={"review_flags": ["MISSING_REVIEW_REASON"]})
    return card


def finalize_payload(payload: SectionExtractionPayload) -> SectionExtractionPayload:
    """Apply every deterministic clean-up in order and return the payload."""
    cleaned = dedupe_card_refs(prune_colliding_aliases(payload))
    flagged = cleaned.model_copy(
        update={"cards": [_mark_missing_review_reason(card) for card in cleaned.cards]}
    )
    return sync_block_refs(flagged)


def finalize_extraction(
    payload: SectionExtractionPayload,
    blocks: list[Block],
    errors: list[str],
) -> SectionExtractionPayload:
    """Strip unknown block ids, run every clean-up, and add the notes to ``errors``."""
    stripped, notes = strip_unknown_blocks(payload, {b.id for b in blocks})
    errors.extend(notes)
    return finalize_payload(stripped)
