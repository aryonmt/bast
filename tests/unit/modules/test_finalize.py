"""Unit tests for the deterministic clean-up and the patch guards of stage 2."""

from typing import Literal

import pytest

from bast_agent.domain.business_model import (
    BlockCoverage,
    BusinessRole,
    Entity,
    SectionExtractionPayload,
)
from bast_agent.domain.cards import (
    BusinessAction,
    ConditionGroup,
    RolePermissionCard,
    RuleCard,
    SourceLink,
)
from bast_agent.domain.dropped_items import dropped_source_blocks
from bast_agent.modules.doc_analysis.consolidation import (
    CardLink,
    ConsolidationPatch,
    MergeAction,
)
from bast_agent.modules.doc_analysis.finalize import (
    dedupe_card_refs,
    finalize_payload,
    sync_block_refs,
)
from bast_agent.modules.doc_analysis.patch_apply import sanitize_patch
from bast_agent.modules.doc_analysis.reference_salvage import mark_blocks_with_lost_rules

pytestmark = pytest.mark.unit


def _role_card(
    local_id: str,
    block: str,
    roles: list[str],
    effect: Literal["allow", "deny"] = "allow",
) -> RolePermissionCard:
    return RolePermissionCard(
        local_id=local_id,
        source_blocks=[block],
        source_links=[SourceLink(block_id=block, relation="primary")],
        actor_roles=roles,
        business_actions=[BusinessAction(verb="approve", resource_ref="entity_a", label="x")],
        effect=effect,
        conditions=ConditionGroup(),
    )


def _payload(cards: list[RuleCard], coverage: list[BlockCoverage]) -> SectionExtractionPayload:
    return SectionExtractionPayload(
        block_coverage=coverage,
        cards=cards,
    )


def test_rule_refs_come_from_the_cards_that_cite_the_block() -> None:
    card = _role_card("rule_a", "b1", ["role_x"])
    payload = _payload(
        [card],
        [BlockCoverage(block_id="b1", disposition="has_rules", rule_refs=[])],
    )
    (cov,) = sync_block_refs(payload).block_coverage
    assert cov.rule_refs == ["rule_a"]


def test_repeated_role_ids_are_removed_from_a_card() -> None:
    card = _role_card("rule_a", "b1", ["role_x", "role_x", "role_y"])
    (out,) = dedupe_card_refs(_payload([card], [])).cards
    assert isinstance(out, RolePermissionCard)
    assert out.actor_roles == ["role_x", "role_y"]


def test_a_role_condition_becomes_actor_roles_before_validation() -> None:
    card = RolePermissionCard.model_validate(
        {
            "local_id": "rule_a",
            "source_blocks": ["b1"],
            "source_links": [{"block_id": "b1", "relation": "primary"}],
            "actor_roles": [],
            "business_actions": [{"verb": "approve", "resource_ref": "entity_a", "label": "x"}],
            "effect": "allow",
            "conditions": {"items": [{"kind": "role_in", "actor_roles": ["role_x", "role_x"]}]},
        }
    )
    assert card.actor_roles == ["role_x"]
    assert card.conditions.items == []


def test_finalize_runs_the_clean_up_steps() -> None:
    card = _role_card("rule_a", "b1", ["role_x", "role_x"])
    payload = _payload([card], [BlockCoverage(block_id="b1", disposition="has_rules")])
    out = finalize_payload(payload)
    kept = out.cards[0]
    assert isinstance(kept, RolePermissionCard)
    assert kept.actor_roles == ["role_x"]
    assert out.block_coverage[0].rule_refs == ["rule_a"]


def test_finalize_removes_ambiguous_and_repeated_aliases() -> None:
    payload = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_order",
                name="سفارش خرید",
                description="سند خرید",
                aliases=["سفارش", "PO", "po"],
                source_blocks=["b1"],
            ),
            Entity(
                local_id="entity_bid",
                name="پیشنهاد",
                description="پیشنهاد تأمین‌کننده",
                aliases=["سفارش", "پیشنهاد قیمت"],
                source_blocks=["b2"],
            ),
        ],
        business_roles=[
            BusinessRole(
                local_id="role_manager",
                name="مدیر خرید",
                description="مدیر خرید سازمان",
                aliases=["PO"],
                source_blocks=["b3"],
            ),
        ],
    )

    result = finalize_payload(payload)

    assert [entity.aliases for entity in result.entities] == [["PO"], ["پیشنهاد قیمت"]]
    assert [role.aliases for role in result.business_roles] == [["PO"]]


def test_finalize_flags_text_only_cards_without_a_model_review_reason() -> None:
    text_only = _role_card("rule_text", "b1", ["role_x"]).model_copy(
        update={"representation": "text_only", "unstructured_summary": "Needs review"}
    )
    annotated = text_only.model_copy(
        update={"local_id": "rule_annotated", "uncertainties": ["Source is ambiguous"]}
    )
    structured = _role_card("rule_structured", "b1", ["role_x"])

    missing, kept, unchanged = finalize_payload(
        _payload([text_only, annotated, structured], [])
    ).cards

    assert missing.representation == "text_only"
    assert missing.unstructured_summary == text_only.unstructured_summary
    assert missing.source_links == text_only.source_links
    assert missing.review_flags == ["MISSING_REVIEW_REASON"]
    assert kept == annotated
    assert unchanged == structured


def _dumps(**kinds: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    base: dict[str, list[dict[str, str]]] = {
        "entities": [],
        "business_roles": [],
        "business_fields": [],
        "cards": [],
        "explicit_principles": [],
    }
    base.update(kinds)
    return base


def test_roles_of_one_batch_are_never_merged() -> None:
    dumps = _dumps(
        business_roles=[
            {"local_id": "s01_p01_role_02", "name": "a"},
            {"local_id": "s01_p01_role_03", "name": "b"},
        ]
    )
    patch = ConsolidationPatch(
        role_merges=[MergeAction(keep="s01_p01_role_02", drop=["s01_p01_role_03"])]
    )
    cleaned, messages = sanitize_patch(dumps, patch)
    assert cleaned.role_merges == []
    assert any("share a batch" in m for m in messages)


def test_roles_of_different_batches_can_still_merge() -> None:
    dumps = _dumps(
        business_roles=[
            {"local_id": "s01_p01_role_02", "name": "a"},
            {"local_id": "s02_p01_role_01", "name": "a2"},
        ]
    )
    patch = ConsolidationPatch(
        role_merges=[MergeAction(keep="s01_p01_role_02", drop=["s02_p01_role_01"])]
    )
    cleaned, _ = sanitize_patch(dumps, patch)
    assert cleaned.role_merges == [MergeAction(keep="s01_p01_role_02", drop=["s02_p01_role_01"])]


def test_a_numeric_cap_is_never_linked_to_a_deny_card() -> None:
    dumps = _dumps(
        cards=[
            {"local_id": "rule_cap", "type": "numeric_limit"},
            {"local_id": "rule_deny", "type": "role_permission", "effect": "deny"},
        ]
    )
    patch = ConsolidationPatch(
        card_links=[CardLink(card_id="rule_cap", applies_to_rule_refs=["rule_deny"])]
    )
    cleaned, messages = sanitize_patch(dumps, patch)
    assert cleaned.card_links == []
    assert messages


def test_a_field_id_with_a_glued_entity_segment_is_repaired() -> None:
    dumps = _dumps(
        business_fields=[
            {"local_id": "s01_p02_field_03", "entity_ref": "s01_p02_entity_01"},
            {"local_id": "s02_p01_field_07", "entity_ref": "s01_p02_entity_01"},
        ]
    )
    patch = ConsolidationPatch(
        field_merges=[MergeAction(keep="s01_p02_entity_01_field_03", drop=["s02_p01_field_07"])]
    )
    cleaned, messages = sanitize_patch(dumps, patch)
    assert cleaned.field_merges == [MergeAction(keep="s01_p02_field_03", drop=["s02_p01_field_07"])]
    assert messages == []


def test_a_block_whose_dropped_rule_nothing_else_cites_becomes_unresolved() -> None:
    kept = _role_card("rule_kept", "b1", ["role_x"])
    payload = _payload(
        [kept],
        [
            BlockCoverage(block_id="b1", disposition="has_rules", rule_refs=["rule_kept"]),
            BlockCoverage(block_id="b2", disposition="has_rules", rule_refs=["rule_gone"]),
        ],
    )
    out = {c.block_id: c for c in mark_blocks_with_lost_rules(payload, {"b1", "b2"}).block_coverage}
    assert out["b1"].disposition == "has_rules"
    assert out["b2"].disposition == "unresolved"
    assert out["b2"].reason_code == "EXTRACTION_FAILED"


def test_dropped_items_name_the_blocks_they_cited() -> None:
    raw = (
        '{"cards": [{"local_id": "rule_a", "source_blocks": ["B-08-09"]}, '
        '{"local_id": "rule_b", "source_blocks": ["B-10-18"]}]}'
    )
    notes = ("cards[1] dropped: actor_roles Field required",)
    assert dropped_source_blocks(raw, notes) == {"B-10-18"}
    assert dropped_source_blocks(None, notes) == set()
