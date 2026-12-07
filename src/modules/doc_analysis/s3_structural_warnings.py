"""Cross-card structural warnings: suspicious cards that are valid in isolation."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.modules.doc_analysis.s3_stable_ids import normalize_name
from src.modules.doc_analysis.s3_structural_card_common import (
    detect_split_capability_allowlists,
    make_error,
)

if TYPE_CHECKING:
    from src.domain.structural_model import StructuralError

__all__ = ["cross_card_warnings"]


def _is_valid(card: dict[str, Any]) -> bool:
    return card.get("validation_status") in {"valid", "valid_text_only"}


def _detect_actorless_transitions(cards: list[dict[str, Any]]) -> list[StructuralError]:
    return [
        make_error(
            "WORKFLOW_TRANSITION_WITHOUT_ACTOR",
            f"Allowing transition {card.get('local_id')} names no actor role",
            "actor_roles",
        )
        for card in cards
        if _is_valid(card)
        and card.get("type") == "workflow_transition"
        and card.get("transition_effect") == "allow"
        and not card.get("actor_roles")
    ]


def _has_closed_actor_allowlist(card: dict[str, Any]) -> bool:
    return any(
        isinstance(r, dict) and r.get("axis") == "actor_allowlist" and r.get("closed") is True
        for r in card.get("restrictions", [])
    )


def _permission_keys(card: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (str(action["resource_ref"]), normalize_name(str(action["verb"])))
        for action in card.get("business_actions", [])
        if isinstance(action, dict) and "resource_ref" in action and "verb" in action
    ]


def _collect_closed_allowlists(
    permissions: list[dict[str, Any]],
) -> dict[tuple[str, str], list[tuple[str, set[str]]]]:
    closed_by_key: dict[tuple[str, str], list[tuple[str, set[str]]]] = defaultdict(list)
    for card in permissions:
        if not _has_closed_actor_allowlist(card):
            continue
        lid = str(card.get("local_id") or "")
        actors = {str(r) for r in card.get("actor_roles", [])}
        for key in _permission_keys(card):
            closed_by_key[key].append((lid, actors))
    return closed_by_key


def _outside_allowlist_warning(
    lid: str,
    actors: set[str],
    key: tuple[str, str],
    closed_entries: list[tuple[str, set[str]]],
) -> StructuralError | None:
    for closed_lid, allowed in closed_entries:
        if closed_lid == lid:
            continue
        outside = sorted(actors - allowed)
        if outside:
            return make_error(
                "ALLOW_OUTSIDE_CLOSED_ALLOWLIST",
                f"Card {lid} allows {outside} to {key[1]} {key[0]}, "
                f"outside its closed allowlist {sorted(allowed)}",
                "actor_roles",
            )
    return None


def _detect_allow_outside_closed_allowlist(cards: list[dict[str, Any]]) -> list[StructuralError]:
    permissions = [
        card
        for card in cards
        if _is_valid(card)
        and card.get("type") == "role_permission"
        and card.get("effect") == "allow"
    ]
    closed_by_key = _collect_closed_allowlists(permissions)
    warnings: list[StructuralError] = []
    for card in permissions:
        lid = str(card.get("local_id") or "")
        actors = {str(r) for r in card.get("actor_roles", [])}
        for key in _permission_keys(card):
            hit = _outside_allowlist_warning(lid, actors, key, closed_by_key.get(key, []))
            if hit is not None:
                warnings.append(hit)
    return warnings


def cross_card_warnings(cards: list[dict[str, Any]]) -> list[StructuralError]:
    """Warnings that need several cards, or a whole card, to be seen."""
    return [
        *detect_split_capability_allowlists(cards),
        *_detect_actorless_transitions(cards),
        *_detect_allow_outside_closed_allowlist(cards),
    ]
