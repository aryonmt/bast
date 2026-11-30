"""Unit tests for the stage 2 review fixes: stage-4 queue, entity-safe links and alias pruning."""

import pytest

from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.modules.doc_analysis.consolidation import CardLink, ConsolidationPatch
from bast_agent.modules.doc_analysis.finalize import prune_colliding_aliases, strip_unknown_blocks
from bast_agent.modules.doc_analysis.patch_apply import sanitize_patch

pytestmark = pytest.mark.unit


def test_a_demoted_supporting_block_with_a_security_signal_stays_pending() -> None:
    payload = SectionExtractionPayload.model_validate(
        {
            "block_coverage": [
                {
                    "block_id": "B-03-42",
                    "disposition": "supporting_only",
                    "semantic_review": "security_relevant",
                }
            ]
        }
    )
    (cov,) = payload.block_coverage
    assert cov.disposition == "context_only"
    assert cov.semantic_review == "pending"


def test_a_limit_is_not_linked_to_a_rule_on_another_entity() -> None:
    dumps = {
        "entities": [],
        "business_roles": [],
        "business_fields": [],
        "explicit_principles": [],
        "cards": [
            {
                "local_id": "rule_cap",
                "type": "numeric_limit",
                "target": {"resource_ref": "entity_a"},
            },
            {
                "local_id": "rule_x",
                "type": "role_permission",
                "effect": "allow",
                "resource_ref": "entity_b",
            },
        ],
    }
    patch = ConsolidationPatch(
        card_links=[CardLink(card_id="rule_cap", applies_to_rule_refs=["rule_x"])]
    )
    cleaned, messages = sanitize_patch(dumps, patch)
    assert cleaned.card_links == []
    assert messages


def test_an_alias_that_names_another_live_entity_is_removed() -> None:
    payload = SectionExtractionPayload.model_validate(
        {
            "entities": [
                {
                    "local_id": "entity_01",
                    "name": "پرونده",
                    "description": "d",
                    "aliases": ["حساب"],
                },
                {"local_id": "entity_02", "name": "حساب", "description": "d", "aliases": []},
            ]
        }
    )
    out = prune_colliding_aliases(payload)
    assert out.entities[0].aliases == []
    assert out.entities[1].aliases == []


def test_a_rule_without_an_entity_is_not_linked_to_a_limit() -> None:
    dumps = {
        "entities": [],
        "business_roles": [],
        "business_fields": [],
        "explicit_principles": [],
        "cards": [
            {
                "local_id": "rule_cap",
                "type": "numeric_limit",
                "target": {"resource_ref": "entity_a"},
            },
            {"local_id": "rule_x", "type": "role_permission", "effect": "allow"},
        ],
    }
    patch = ConsolidationPatch(
        card_links=[CardLink(card_id="rule_cap", applies_to_rule_refs=["rule_x"])]
    )
    cleaned, _ = sanitize_patch(dumps, patch)
    assert cleaned.card_links == []


def test_an_unknown_block_id_is_dropped_and_the_role_is_kept() -> None:
    payload = SectionExtractionPayload.model_validate(
        {
            "business_roles": [
                {
                    "local_id": "role_01",
                    "name": "کارشناس",
                    "description": "d",
                    "source_blocks": ["B-03-03", "B-16"],
                }
            ]
        }
    )
    stripped, notes = strip_unknown_blocks(payload, {"B-03-03"})
    (role,) = stripped.business_roles
    assert notes == ["role role_01 cites unknown block B-16; removed"]
    assert role.source_blocks == ["B-03-03"]
