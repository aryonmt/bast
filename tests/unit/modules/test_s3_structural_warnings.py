"""Cross-card structural warnings that expose silent extraction mistakes."""

from typing import Any

import pytest

from src.modules.doc_analysis.s3_structural_warnings import cross_card_warnings

pytestmark = pytest.mark.unit


def _permission(
    local_id: str, roles: list[str], verb: str, *, closed: bool = False, effect: str = "allow"
) -> dict[str, Any]:
    return {
        "local_id": local_id,
        "type": "role_permission",
        "validation_status": "valid",
        "actor_roles": roles,
        "business_actions": [{"verb": verb, "resource_ref": "offer"}],
        "effect": effect,
        "restrictions": [{"axis": "actor_allowlist", "closed": True}] if closed else [],
    }


def _transition(local_id: str, roles: list[str], effect: str = "allow") -> dict[str, Any]:
    return {
        "local_id": local_id,
        "type": "workflow_transition",
        "validation_status": "valid",
        "actor_roles": roles,
        "transition_effect": effect,
        "resource_ref": "survey",
        "business_action": {"verb": "approve", "resource_ref": "survey"},
    }


def _codes(cards: list[dict[str, Any]]) -> list[str]:
    return [w.code for w in cross_card_warnings(cards)]


def test_allowing_transition_without_actor_is_flagged() -> None:
    assert _codes([_transition("t1", [])]) == ["WORKFLOW_TRANSITION_WITHOUT_ACTOR"]


def test_transition_with_actor_or_denying_effect_is_not_flagged() -> None:
    assert _codes([_transition("t1", ["reviewer"]), _transition("t2", [], "deny")]) == []


def test_allow_for_a_role_outside_a_closed_allowlist_is_flagged() -> None:
    cards = [
        _permission("c1", ["owner"], "accept", closed=True),
        _permission("c2", ["owner", "buyer"], "accept"),
    ]

    warnings = cross_card_warnings(cards)

    assert [w.code for w in warnings] == ["ALLOW_OUTSIDE_CLOSED_ALLOWLIST"]
    assert "buyer" in warnings[0].message


def test_allow_inside_the_closed_allowlist_and_deny_cards_are_fine() -> None:
    cards = [
        _permission("c1", ["owner"], "accept", closed=True),
        _permission("c2", ["owner"], "accept"),
        _permission("c3", ["buyer"], "accept", effect="deny"),
    ]

    assert _codes(cards) == []
