"""Cross-card structural warnings: suspicious cards that are valid in isolation."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.modules.doc_analysis.structural_card_common import (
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
        (str(action["resource_ref"]), str(action["verb"]))
        for action in card.get("business_actions", [])
        if isinstance(action, dict) and "resource_ref" in action and "verb" in action
    ]


def _detect_allow_outside_closed_allowlist(cards: list[dict[str, Any]]) -> list[StructuralError]:
    closed: dict[tuple[str, str], set[str]] = defaultdict(set)
    permissions = [
        card
        for card in cards
        if _is_valid(card)
        and card.get("type") == "role_permission"
        and card.get("effect") == "allow"
    ]
    for card in permissions:
        if _has_closed_actor_allowlist(card):
            for key in _permission_keys(card):
                closed[key].update(str(r) for r in card.get("actor_roles", []))
    warnings: list[StructuralError] = []
    for card in permissions:
        for key in _permission_keys(card):
            outside = sorted({str(r) for r in card.get("actor_roles", [])} - closed.get(key, set()))
            if key in closed and outside:
                warnings.append(
                    make_error(
                        "ALLOW_OUTSIDE_CLOSED_ALLOWLIST",
                        f"Card {card.get('local_id')} allows {outside} to {key[1]} {key[0]}, "
                        f"outside its closed allowlist {sorted(closed[key])}",
                        "actor_roles",
                    )
                )
    return warnings


def cross_card_warnings(cards: list[dict[str, Any]]) -> list[StructuralError]:
    """Warnings that need several cards, or a whole card, to be seen."""
    return [
        *detect_split_capability_allowlists(cards),
        *_detect_actorless_transitions(cards),
        *_detect_allow_outside_closed_allowlist(cards),
    ]
