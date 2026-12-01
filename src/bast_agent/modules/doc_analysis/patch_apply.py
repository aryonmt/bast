"""Applying the model's patch: drop invalid parts, preserve provenance, and rewrite references."""

from __future__ import annotations

import re
from typing import Any

from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.modules.doc_analysis.card_links import card_resource_refs
from bast_agent.modules.doc_analysis.consolidation import (
    CardLink,
    ConsolidationPatch,
    MergeAction,
    PatchError,
    _as_list,
    _replace_refs,
)
from bast_agent.modules.doc_analysis.patch_ids import _repair_ids

_BATCH_PREFIX = re.compile(r"^(s\d+_p\d+)_")


def _batch_of(item_id: str) -> str | None:
    """Return the batch prefix of a prefixed id such as ``s01_p01``; ``None`` when there is none."""
    match = _BATCH_PREFIX.match(item_id)
    return match.group(1) if match else None


def _kind_ids(dumps: dict[str, Any]) -> dict[str, set[str]]:
    return {
        "entity": {item["local_id"] for item in dumps["entities"]},
        "role": {item["local_id"] for item in dumps["business_roles"]},
        "field": {item["local_id"] for item in dumps["business_fields"]},
        "card": {item["local_id"] for item in dumps["cards"]},
        "principle": {item["local_id"] for item in dumps["explicit_principles"]},
    }


_GROUPS = (
    ("entity", "entity_merges"),
    ("role", "role_merges"),
    ("field", "field_merges"),
    ("card", "card_merges"),
    ("principle", "principle_merges"),
)


def _resolve_remap(actions: list[MergeAction]) -> dict[str, str]:
    remap = {dropped: action.keep for action in actions for dropped in action.drop}
    for _ in range(len(remap) + 1):
        remap = {key: remap.get(value, value) for key, value in remap.items()}
    return remap


def _sanitize_card_links(
    dumps: dict[str, Any],
    patch: ConsolidationPatch,
    used: set[str],
    messages: list[str],
) -> list[CardLink]:
    """Keep the links from a numeric_limit card to the valid rules it constrains.

    A cap is a limit on what an allowed operation may do, and it must act on the same entity. A
    link to a deny card or to another entity is dropped; the valid targets of a link are kept.
    """
    by_id = {item["local_id"]: item for item in dumps["cards"]}
    live_ids = set(by_id) - used
    links: list[CardLink] = []
    for link in patch.card_links:
        if not link.applies_to_rule_refs:
            continue
        limit = by_id.get(link.card_id)
        if link.card_id not in live_ids or limit is None or limit.get("type") != "numeric_limit":
            messages.append(f"card_links: skipped link from {link.card_id}")
            continue
        refs = [ref for ref in link.applies_to_rule_refs if ref in live_ids]
        valid = _valid_targets(refs, by_id, limit)
        valid_refs = [ref for ref in refs if ref in valid]
        if len(valid_refs) < len(link.applies_to_rule_refs):
            messages.append(f"card_links: dropped invalid target(s) from {link.card_id}")
        if valid_refs:
            links.append(CardLink(card_id=link.card_id, applies_to_rule_refs=valid_refs))
    return links


def _valid_targets(
    targets: list[str] | set[str],
    cards: dict[str, Any],
    limit: dict[str, Any],
) -> set[str]:
    """The targets that are live, non-numeric, allow-side rules on the limit's entity."""
    limit_refs = card_resource_refs(limit)
    valid: set[str] = set()
    for ref in targets:
        item = cards.get(ref)
        if item is None or item.get("type") == "numeric_limit":
            continue
        if "deny" in (item.get("effect"), item.get("transition_effect")):
            continue
        item_refs = card_resource_refs(item)
        # Fail closed: a link needs a shared entity; a card with no entity is not linked.
        if not (limit_refs and item_refs and limit_refs & item_refs):
            continue
        valid.add(ref)
    return valid


def _filter_cross_entity_field_merges(
    dumps: dict[str, Any],
    entity_actions: list[MergeAction],
    field_actions: list[MergeAction],
    messages: list[str],
) -> list[MergeAction]:
    """Drop any field merge whose fields belong to different entities after entity_merges."""
    entity_remap = _resolve_remap(entity_actions)
    field_owner = {
        item["local_id"]: entity_remap.get(item["entity_ref"], item["entity_ref"])
        for item in dumps["business_fields"]
    }
    valid: list[MergeAction] = []
    for action in field_actions:
        keep_owner = field_owner.get(action.keep)
        same_entity_drops: list[str] = []
        for dropped in action.drop:
            if field_owner.get(dropped) != keep_owner:
                messages.append(
                    f"field_merges: skipped {dropped} -> {action.keep} (different entities)"
                )
            else:
                same_entity_drops.append(dropped)
        if same_entity_drops:
            valid.append(MergeAction(keep=action.keep, drop=same_entity_drops))
    return valid


def _card_signature(dumps: dict[str, Any], card_id: str) -> tuple[object, ...]:
    """The type and the effect of a card: two cards may merge only when these agree."""
    for item in dumps["cards"]:
        if item["local_id"] == card_id:
            return (item.get("type"), item.get("effect"), item.get("transition_effect"))
    return ()


def sanitize_patch(
    dumps: dict[str, Any],
    patch: ConsolidationPatch,
) -> tuple[ConsolidationPatch, list[str]]:
    """Keep every valid action of the patch and report the rest."""
    ids = _kind_ids(dumps)
    patch = _repair_ids(patch, set().union(*ids.values()))
    messages: list[str] = []
    used: set[str] = set()
    cleaned: dict[str, list[MergeAction]] = {}
    keeps: set[str] = set()
    for kind, attribute in _GROUPS:
        kept_actions: list[MergeAction] = []
        for action in getattr(patch, attribute):
            if action.keep not in ids[kind] or action.keep in used:
                messages.append(f"{attribute}: unknown or dropped id to keep: {action.keep}")
                continue
            drops: list[str] = []
            for dropped in action.drop:
                if dropped not in ids[kind] or dropped == action.keep or dropped in used:
                    messages.append(f"{attribute}: id {dropped} skipped for {action.keep}")
                    continue
                if kind == "card" and _card_signature(dumps, dropped) != _card_signature(
                    dumps, action.keep
                ):
                    # Cards of another type or effect state different rules: never one card.
                    messages.append(f"{attribute}: {dropped} differs from {action.keep}, skipped")
                    continue
                batch = _batch_of(dropped)
                if batch is not None and batch == _batch_of(action.keep):
                    # Items one batch defined as separate are separate in the document.
                    messages.append(f"{attribute}: {dropped} and {action.keep} share a batch")
                    continue
                if dropped in keeps:
                    messages.append(f"{attribute}: id {dropped} is kept elsewhere, skipped")
                    continue
                drops.append(dropped)
                used.add(dropped)
            if drops:
                keeps.add(action.keep)
                kept_actions.append(MergeAction(keep=action.keep, drop=drops))
        cleaned[attribute] = kept_actions

    cleaned["field_merges"] = _filter_cross_entity_field_merges(
        dumps, cleaned["entity_merges"], cleaned["field_merges"], messages
    )
    links = _sanitize_card_links(dumps, patch, used, messages)
    return ConsolidationPatch(card_links=links, **cleaned), messages


def _collect_remap(patch: ConsolidationPatch) -> dict[str, str]:
    remap: dict[str, str] = {}
    for _kind, attribute in _GROUPS:
        for action in getattr(patch, attribute):
            for dropped in action.drop:
                remap[dropped] = action.keep
    for _ in range(len(remap) + 1):
        remap = {key: remap.get(value, value) for key, value in remap.items()}
    if any(key == value for key, value in remap.items()):
        msg = "merges form a loop"
        raise PatchError(msg)
    return remap


def _merge_named_metadata(
    items: list[dict[str, Any]],
    actions: list[MergeAction],
    *,
    has_aliases: bool,
) -> None:
    """Fold dropped items' source_blocks and names/aliases into their kept item."""
    by_id = {item["local_id"]: item for item in items}
    for action in actions:
        keep = by_id[action.keep]
        blocks = set(_as_list(keep.get("source_blocks")))
        aliases = set(_as_list(keep.get("aliases"))) if has_aliases else set()
        keep_name = str(keep.get("name", ""))
        for dropped in action.drop:
            src = by_id[dropped]
            blocks |= set(_as_list(src.get("source_blocks")))
            if has_aliases:
                aliases |= set(_as_list(src.get("aliases")))
                dropped_name = str(src.get("name", ""))
                if dropped_name and dropped_name != keep_name:
                    aliases.add(dropped_name)
        keep["source_blocks"] = sorted(blocks)
        if has_aliases:
            keep["aliases"] = sorted(aliases)


def apply_patch(
    combined: SectionExtractionPayload,
    patch: ConsolidationPatch,
) -> tuple[SectionExtractionPayload, list[str]]:
    """Apply the valid part of the patch; return the result and messages about what was skipped."""
    dumps: dict[str, Any] = combined.model_dump(mode="json")
    patch, messages = sanitize_patch(dumps, patch)
    remap = _collect_remap(patch)

    _merge_named_metadata(dumps["entities"], patch.entity_merges, has_aliases=True)
    _merge_named_metadata(dumps["business_roles"], patch.role_merges, has_aliases=True)
    _merge_named_metadata(dumps["business_fields"], patch.field_merges, has_aliases=True)
    _merge_named_metadata(dumps["explicit_principles"], patch.principle_merges, has_aliases=False)

    cards_by_id = {item["local_id"]: item for item in dumps["cards"]}
    for action in patch.card_merges:
        keep = cards_by_id[action.keep]
        for dropped in action.drop:
            merged_blocks = set(_as_list(keep.get("source_blocks")))
            merged_blocks |= set(_as_list(cards_by_id[dropped].get("source_blocks")))
            keep["source_blocks"] = sorted(merged_blocks)
            links = list(keep.get("source_links") or []) + list(
                cards_by_id[dropped].get("source_links") or []
            )
            unique = {(link["block_id"], link["relation"]): link for link in links}
            keep["source_links"] = list(unique.values())

    for field in ("entities", "business_roles", "business_fields", "cards", "explicit_principles"):
        dumps[field] = [item for item in dumps[field] if item["local_id"] not in remap]
    rewritten: dict[str, Any] = _replace_refs(dumps, remap)

    live_cards = {item["local_id"]: item for item in rewritten["cards"]}
    for link in patch.card_links:
        card_id = remap.get(link.card_id, link.card_id)
        card = live_cards.get(card_id)
        targets = {remap.get(ref, ref) for ref in link.applies_to_rule_refs}
        if card is None or card.get("type") != "numeric_limit" or card_id in targets:
            messages.append(f"card_links: skipped link from {link.card_id} after merging")
            continue
        valid = _valid_targets(targets, live_cards, card)
        if not valid:
            messages.append(f"card_links: skipped invalid target(s) from {link.card_id}")
            continue
        refs = set(_as_list(card.get("applies_to_rule_refs"))) | valid
        card["applies_to_rule_refs"] = sorted(refs)
    return SectionExtractionPayload.model_validate(rewritten), messages
