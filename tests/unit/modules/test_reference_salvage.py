"""Unit tests for ``drop_invalid_references``: dropped rules must not vanish silently."""

import pytest

from bast_agent.domain.business_model import BlockCoverage, SectionExtractionPayload
from bast_agent.domain.cards import (
    BusinessAction,
    ConditionGroup,
    RolePermissionCard,
    SourceLink,
)
from bast_agent.modules.doc_analysis.reference_salvage import drop_invalid_references

pytestmark = pytest.mark.unit


def _role_card(local_id: str, block: str, actor: str) -> RolePermissionCard:
    return RolePermissionCard(
        local_id=local_id,
        source_blocks=[block],
        source_links=[SourceLink(block_id=block, relation="primary")],
        actor_roles=[actor],
        business_actions=[BusinessAction(verb="approve", resource_ref="entity_a", label="approve")],
        effect="allow",
        conditions=ConditionGroup(),
    )


def _payload(
    cards: list[RolePermissionCard], coverage: list[BlockCoverage]
) -> SectionExtractionPayload:
    return SectionExtractionPayload.model_validate(
        {
            "entities": [{"local_id": "entity_a", "name": "a", "description": "a"}],
            "business_roles": [{"local_id": "role_ok", "name": "ok", "description": "ok"}],
            "cards": [c.model_dump(mode="json") for c in cards],
            "block_coverage": [c.model_dump(mode="json") for c in coverage],
        }
    )


def test_a_bad_card_is_dropped_and_reported() -> None:
    good = _role_card("rule_good", "b1", "role_ok")
    bad = _role_card("rule_bad", "b2", "role_missing")
    payload = _payload(
        [good, bad],
        [
            BlockCoverage(block_id="b1", disposition="has_rules", rule_refs=["rule_good"]),
            BlockCoverage(block_id="b2", disposition="has_rules", rule_refs=["rule_bad"]),
        ],
    )
    result, messages = drop_invalid_references(payload)
    assert [c.local_id for c in result.cards] == ["rule_good"]
    assert any("rule_bad" in m for m in messages)


def test_a_block_that_lost_its_only_rule_becomes_unresolved() -> None:
    bad = _role_card("rule_bad", "b2", "role_missing")
    payload = _payload(
        [bad],
        [BlockCoverage(block_id="b2", disposition="has_rules", rule_refs=["rule_bad"])],
    )
    result, _ = drop_invalid_references(payload)
    coverage = {c.block_id: c for c in result.block_coverage}
    assert coverage["b2"].disposition == "unresolved"
    assert coverage["b2"].reason_code == "EXTRACTION_FAILED"
    assert coverage["b2"].rule_refs == []


def test_a_block_that_keeps_a_valid_rule_stays_has_rules() -> None:
    good = _role_card("rule_good", "b1", "role_ok")
    bad = _role_card("rule_bad", "b1", "role_missing")
    payload = _payload(
        [good, bad],
        [
            BlockCoverage(
                block_id="b1", disposition="has_rules", rule_refs=["rule_good", "rule_bad"]
            )
        ],
    )
    result, _ = drop_invalid_references(payload)
    (cov,) = result.block_coverage
    assert cov.disposition == "has_rules"
    assert cov.rule_refs == ["rule_good"]
