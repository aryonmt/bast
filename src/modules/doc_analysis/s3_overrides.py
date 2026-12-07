"""Apply human ``rules_override.json`` entries (``replace``, ``add``, ``disable``) in stage 3."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.domain.structural_model import OverrideOutcome
from src.modules.doc_analysis.s3_structural_card_checks import validate_single_card
from src.modules.doc_analysis.s3_structural_card_common import ValidRefIndex, make_error
from src.modules.doc_analysis.s3_structural_checks import assign_card_stable_ids

if TYPE_CHECKING:
    from src.modules.doc_analysis.s3_stable_ids import NameLookup


def _extract_raw_list(raw_payload: object) -> tuple[list[object] | None, list[OverrideOutcome]]:
    if isinstance(raw_payload, list):
        return raw_payload, []
    if isinstance(raw_payload, dict):
        if isinstance(raw_payload.get("overrides"), list):
            return raw_payload["overrides"], []
        if isinstance(raw_payload.get("actions"), list):
            return raw_payload["actions"], []
    err = make_error("INVALID_OVERRIDE_PAYLOAD", "Expected list or object with 'overrides'")
    return None, [OverrideOutcome(index=0, action="unknown", applied=False, errors=[err])]


def extract_override_entries(
    raw_payload: object,
) -> tuple[list[tuple[int, dict[str, Any]]], list[OverrideOutcome]]:
    """Normalize ``rules_override.json`` into a list of override action dicts."""
    entries, parse_errs = _extract_raw_list(raw_payload)
    if entries is None:
        return [], parse_errs
    valid_dicts: list[tuple[int, dict[str, Any]]] = []
    malformed: list[OverrideOutcome] = []
    for idx, entry in enumerate(entries):
        if isinstance(entry, dict):
            valid_dicts.append((idx, entry))
        else:
            err = make_error("INVALID_OVERRIDE_ENTRY", "Override entry must be an object")
            malformed.append(
                OverrideOutcome(index=idx, action="unknown", applied=False, errors=[err])
            )
    return valid_dicts, malformed


def _find_target_index(cards: list[dict[str, Any]], entry: dict[str, Any]) -> int | None:
    """Return the one card the entry names; ``None`` if zero or several match, or they clash."""
    target_key = entry.get("target_rule_key")
    target_local = entry.get("target_local_id")
    by_key = {i for i, c in enumerate(cards) if target_key and c.get("rule_key") == target_key}
    by_local = {
        i for i, c in enumerate(cards) if target_local and c.get("local_id") == target_local
    }
    if target_key and target_local and by_key != by_local:
        return None
    matches = by_key if target_key else by_local
    return next(iter(matches)) if len(matches) == 1 else None


def _apply_replace(
    index: int,
    entry: dict[str, Any],
    cards: list[dict[str, Any]],
    ref_index: ValidRefIndex,
) -> OverrideOutcome:
    target = entry.get("target_rule_key") or entry.get("target_local_id")
    pos = _find_target_index(cards, entry)
    if pos is None:
        err = make_error("OVERRIDE_TARGET_NOT_FOUND", f"Target card not found: {target!r}")
        return OverrideOutcome(
            index=index,
            action="replace",
            target=str(target) if target else None,
            applied=False,
            errors=[err],
        )
    replacement = entry.get("card")
    if not isinstance(replacement, dict):
        err = make_error("MISSING_OVERRIDE_CARD", "replace action requires a card object")
        return OverrideOutcome(
            index=index, action="replace", target=str(target), applied=False, errors=[err]
        )
    other_ids = {str(c.get("local_id")) for i, c in enumerate(cards) if i != pos}
    new_lid = replacement.get("local_id")
    is_dup = isinstance(new_lid, str) and new_lid in other_ids
    status, errs = validate_single_card(replacement, ref_index, is_duplicate_id=is_dup)
    if status == "rejected":
        return OverrideOutcome(
            index=index, action="replace", target=str(target), applied=False, errors=errs
        )
    old_lid = cards[pos].get("local_id")
    if isinstance(old_lid, str) and old_lid != new_lid:
        ref_index.card_types.pop(old_lid, None)
    cards[pos] = {
        **replacement,
        "rule_key": None,
        "rule_version": None,
        "origin": "human_override",
        "validation_status": status,
        "validation_errors": [],
    }
    if isinstance(new_lid, str):
        ref_index.card_types[new_lid] = str(replacement.get("type", ""))
    return OverrideOutcome(
        index=index,
        action="replace",
        target=str(target),
        applied=True,
        result_local_id=str(replacement.get("local_id")),
    )


def _apply_add(
    index: int,
    entry: dict[str, Any],
    cards: list[dict[str, Any]],
    ref_index: ValidRefIndex,
) -> OverrideOutcome:
    new_card = entry.get("card")
    if not isinstance(new_card, dict):
        err = make_error("MISSING_OVERRIDE_CARD", "add action requires a card object")
        return OverrideOutcome(index=index, action="add", applied=False, errors=[err])
    existing_ids = {str(c.get("local_id")) for c in cards}
    new_lid = new_card.get("local_id")
    is_dup = isinstance(new_lid, str) and new_lid in existing_ids
    status, errs = validate_single_card(new_card, ref_index, is_duplicate_id=is_dup)
    if status == "rejected":
        return OverrideOutcome(index=index, action="add", applied=False, errors=errs)
    cards.append(
        {
            **new_card,
            "rule_key": None,
            "rule_version": None,
            "origin": "human_override",
            "validation_status": status,
            "validation_errors": [],
        }
    )
    if isinstance(new_lid, str):
        ref_index.card_types[new_lid] = str(new_card.get("type", ""))
    return OverrideOutcome(index=index, action="add", applied=True, result_local_id=str(new_lid))


def _apply_disable(
    index: int,
    entry: dict[str, Any],
    cards: list[dict[str, Any]],
    ref_index: ValidRefIndex,
) -> OverrideOutcome:
    target = entry.get("target_rule_key") or entry.get("target_local_id")
    reason = entry.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        err = make_error("MISSING_DISABLE_REASON", "disable action requires a non-empty reason")
        return OverrideOutcome(
            index=index,
            action="disable",
            target=str(target) if target else None,
            applied=False,
            errors=[err],
        )
    pos = _find_target_index(cards, entry)
    if pos is None:
        err = make_error("OVERRIDE_TARGET_NOT_FOUND", f"Target card not found: {target!r}")
        return OverrideOutcome(
            index=index,
            action="disable",
            target=str(target) if target else None,
            applied=False,
            errors=[err],
        )
    cards[pos]["validation_status"] = "disabled_by_override"
    cards[pos]["disabled_reason"] = reason.strip()
    disabled_lid = cards[pos].get("local_id")
    if isinstance(disabled_lid, str):
        ref_index.card_types.pop(disabled_lid, None)
    return OverrideOutcome(
        index=index,
        action="disable",
        target=str(target),
        applied=True,
        result_local_id=str(cards[pos].get("local_id")),
        result_rule_key=cards[pos].get("rule_key"),
    )


def _apply_single_override(
    idx: int,
    entry: dict[str, Any],
    cards: list[dict[str, Any]],
    ref_index: ValidRefIndex,
) -> OverrideOutcome:
    action = str(entry.get("action", ""))
    if action == "replace":
        return _apply_replace(idx, entry, cards, ref_index)
    if action == "add":
        return _apply_add(idx, entry, cards, ref_index)
    if action == "disable":
        return _apply_disable(idx, entry, cards, ref_index)
    err = make_error("INVALID_OVERRIDE_ACTION", f"Unsupported action: {action!r}")
    return OverrideOutcome(index=idx, action=action or "unknown", applied=False, errors=[err])


def apply_rules_overrides(
    raw_override_payload: object,
    cards: list[dict[str, Any]],
    ref_index: ValidRefIndex,
    lookup: NameLookup,
    *,
    applied_slots: dict[int, int] | None = None,
) -> list[OverrideOutcome]:
    """Apply ``rules_override.json`` entries to validated cards in place and recompute IDs."""
    entries, outcomes = extract_override_entries(raw_override_payload)
    for idx, entry in entries:
        pos = len(cards) if entry.get("action") == "add" else _find_target_index(cards, entry)
        outcome = _apply_single_override(idx, entry, cards, ref_index)
        outcomes.append(outcome)
        if outcome.applied and pos is not None and applied_slots is not None:
            applied_slots[idx] = pos
    outcomes.sort(key=lambda outcome: outcome.index)
    _revalidate_active_cards(cards, ref_index)
    assign_card_stable_ids(cards, lookup)
    by_lid = {str(c.get("local_id")): c.get("rule_key") for c in cards}
    for outcome in outcomes:
        if outcome.applied and outcome.result_local_id and not outcome.result_rule_key:
            outcome.result_rule_key = by_lid.get(outcome.result_local_id)
    return outcomes


def _revalidate_active_cards(cards: list[dict[str, Any]], ref_index: ValidRefIndex) -> None:
    # Disabling, renaming or changing a rule's type can invalidate dependants,
    # including cards validated before the override. Propagate until stable.
    while True:
        ref_index.card_types.clear()
        ref_index.card_types.update(
            (str(card["local_id"]), str(card["type"]))
            for card in cards
            if card["validation_status"] == "valid"
        )
        rejected = False
        for card in cards:
            if card["validation_status"] not in {"valid", "valid_text_only"}:
                continue
            status, errors = validate_single_card(card, ref_index)
            if status == "rejected":
                card["validation_status"] = status
                card["validation_errors"] = [error.model_dump(mode="json") for error in errors]
                rejected = True
        if not rejected:
            return
