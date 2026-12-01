"""Unit tests for the targeted retry merge: the base answer is never replaced or overwritten."""

import pytest

from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.domain.cards import RolePermissionCard
from bast_agent.modules.doc_analysis.pass1 import _merge_retry_payload

pytestmark = pytest.mark.unit


def _card(local_id: str, block: str, role: str = "role_x") -> dict[str, object]:
    return {
        "type": "role_permission",
        "local_id": local_id,
        "source_blocks": [block],
        "source_links": [{"block_id": block, "relation": "primary"}],
        "actor_roles": [role],
        "business_actions": [{"verb": "approve", "resource_ref": "entity_01", "label": "x"}],
        "effect": "allow",
    }


def _payload(
    cards: list[dict[str, object]], coverage: list[dict[str, object]], **extra: object
) -> SectionExtractionPayload:
    data: dict[str, object] = {
        "entities": [{"local_id": "entity_01", "name": "پرونده", "description": "d"}],
        "business_roles": [{"local_id": "role_x", "name": "کارشناس", "description": "d"}],
        "cards": cards,
        "block_coverage": coverage,
    }
    data.update(extra)
    return SectionExtractionPayload.model_validate(data)


def test_a_colliding_card_id_keeps_the_base_card() -> None:
    base = _payload(
        [_card("rule_01", "b1")],
        [
            {"block_id": "b1", "disposition": "has_rules", "rule_refs": ["rule_01"]},
            {
                "block_id": "b2",
                "disposition": "unresolved",
                "reason_code": "EXTRACTION_FAILED",
                "reason": "r",
            },
        ],
    )
    retry = _payload(
        [_card("rule_01", "b2")],
        [{"block_id": "b2", "disposition": "has_rules", "rule_refs": ["rule_01"]}],
    )
    merged = _merge_retry_payload(base, retry, {"b2"})
    ids = [c.local_id for c in merged.cards]
    assert "rule_01" in ids
    assert "r1_rule_01" in ids
    cov = {c.block_id: c for c in merged.block_coverage}
    assert cov["b1"].rule_refs == ["rule_01"]
    assert cov["b2"].disposition == "has_rules"
    assert cov["b2"].rule_refs == ["r1_rule_01"]


def test_a_retry_with_more_cards_never_replaces_the_base() -> None:
    base = _payload(
        [_card("rule_01", "b1"), _card("rule_02", "b1")],
        [
            {"block_id": "b1", "disposition": "has_rules", "rule_refs": ["rule_01", "rule_02"]},
            {
                "block_id": "b2",
                "disposition": "unresolved",
                "reason_code": "EXTRACTION_FAILED",
                "reason": "r",
            },
        ],
    )
    retry = _payload(
        [_card("rule_01", "b1"), _card("rule_02", "b1"), _card("rule_03", "b2")],
        [{"block_id": "b2", "disposition": "has_rules", "rule_refs": ["rule_03"]}],
    )
    merged = _merge_retry_payload(base, retry, {"b2"})
    ids = [c.local_id for c in merged.cards]
    assert ids[:2] == ["rule_01", "rule_02"]
    assert ids.count("r1_rule_03") == 1
    # Retry cards that do not cite a retried block are dropped.
    assert "r1_rule_01" not in ids


def test_a_name_match_is_mapped_to_the_base_item() -> None:
    base = _payload(
        [_card("rule_01", "b1")],
        [
            {"block_id": "b1", "disposition": "has_rules", "rule_refs": ["rule_01"]},
            {
                "block_id": "b2",
                "disposition": "unresolved",
                "reason_code": "EXTRACTION_FAILED",
                "reason": "r",
            },
        ],
    )
    retry = _payload(
        [_card("rule_05", "b2", role="role_y")],
        [{"block_id": "b2", "disposition": "has_rules", "rule_refs": ["rule_05"]}],
        business_roles=[{"local_id": "role_y", "name": "کارشناس", "description": "d"}],
    )
    merged = _merge_retry_payload(base, retry, {"b2"})
    assert [r.local_id for r in merged.business_roles] == ["role_x"]
    card = next(c for c in merged.cards if c.local_id == "r1_rule_05")
    assert isinstance(card, RolePermissionCard)
    assert card.actor_roles == ["role_x"]
