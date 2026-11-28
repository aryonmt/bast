"""Unit tests for local_id prefixing, per-card isolation and coverage normalization."""

from __future__ import annotations

import pytest

from bast_agent.domain.blocks import Block
from bast_agent.domain.business_model import (
    BlockCoverage,
    BusinessField,
    BusinessRole,
    Entity,
    ExplicitPrinciple,
    PrincipleScope,
    PrincipleStatement,
    SectionExtractionPayload,
)
from bast_agent.domain.cards import (
    BusinessAction,
    NumericLimitCard,
    NumericTarget,
    RolePermissionCard,
    SourceLink,
)
from bast_agent.modules.doc_analysis.prefixing import prefix_section_payload
from bast_agent.modules.doc_analysis.validation import normalize_and_validate_payload


def _block(block_id: str, *, structural: bool = False) -> Block:
    return Block(
        id=block_id,
        type="heading" if structural else "paragraph",
        structural=structural,
        text="متن نمونه",
        section_no="01",
        block_no="01",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=16,
    )


@pytest.mark.unit
def test_prefix_section_payload_namespaces_all_ids_and_refs() -> None:
    """Prefixing rewrites every local_id and internal reference consistently."""
    payload = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="سفارش",
                source_blocks=["B-01-01"],
            )
        ],
        business_roles=[
            BusinessRole(
                local_id="role_01",
                name="مدیر",
                description="مدیر",
                source_blocks=["B-01-01"],
            )
        ],
        business_fields=[
            BusinessField(
                local_id="field_01",
                entity_ref="entity_01",
                name="مبلغ",
                description="مبلغ",
                source_blocks=["B-01-02"],
            )
        ],
        cards=[
            RolePermissionCard(
                local_id="rule_01",
                actor_roles=["role_01"],
                business_actions=[
                    BusinessAction(verb="approve", resource_ref="entity_01", label="تأیید")
                ],
                effect="allow",
                source_blocks=["B-01-01"],
                source_links=[SourceLink(block_id="B-01-01", relation="primary")],
            ),
            NumericLimitCard(
                local_id="rule_02",
                target=NumericTarget(
                    kind="resource_field",
                    resource_ref="entity_01",
                    field_ref="field_01",
                    business_action=BusinessAction(
                        verb="approve", resource_ref="entity_01", label="تأیید"
                    ),
                ),
                operator="lte",
                value=100,
                unit="IRR",
                aggregation="per_resource",
                applies_to_rule_refs=["rule_01"],
                source_blocks=["B-01-02"],
                source_links=[SourceLink(block_id="B-01-02", relation="primary")],
            ),
        ],
        explicit_principles=[
            ExplicitPrinciple(
                local_id="principle_01",
                kind="separation_of_duties",
                statement=PrincipleStatement(
                    subject_ref="entity_01", invariant="creator_must_not_be_approver"
                ),
                scope=PrincipleScope(resource_ref="entity_01", actor_refs=["role_01"]),
                source_blocks=["B-01-02"],
            )
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-01-01",
                disposition="has_rules",
                rule_refs=["rule_01"],
                semantic_review="not_required",
            )
        ],
    )

    prefixed = prefix_section_payload(payload, "s01_p01")

    assert prefixed.entities[0].local_id == "s01_p01_entity_01"
    assert prefixed.business_fields[0].entity_ref == "s01_p01_entity_01"
    num_card = prefixed.cards[1]
    assert isinstance(num_card, NumericLimitCard)
    assert num_card.applies_to_rule_refs == ["s01_p01_rule_01"]
    assert num_card.target.field_ref == "s01_p01_field_01"
    assert prefixed.explicit_principles[0].scope.actor_refs == ["s01_p01_role_01"]
    assert prefixed.block_coverage[0].rule_refs == ["s01_p01_rule_01"]


@pytest.mark.unit
def test_isolates_invalid_card_and_normalizes_coverage() -> None:
    """A card referencing a fake block_id is rejected without dropping valid cards."""
    blocks = [
        _block("B-01-01", structural=True),
        _block("B-01-02"),
        _block("B-01-03"),
        _block("B-01-04"),
    ]
    payload = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="سفارش",
                source_blocks=["B-01-02"],
            )
        ],
        business_roles=[
            BusinessRole(
                local_id="role_01",
                name="مدیر",
                description="مدیر",
                source_blocks=["B-01-02"],
            )
        ],
        cards=[
            RolePermissionCard(
                local_id="rule_01",
                actor_roles=["role_01"],
                business_actions=[
                    BusinessAction(verb="approve", resource_ref="entity_01", label="تأیید")
                ],
                effect="allow",
                source_blocks=["B-01-02"],
                source_links=[SourceLink(block_id="B-01-02", relation="primary")],
            ),
            RolePermissionCard(
                local_id="rule_bad",
                actor_roles=["role_01"],
                business_actions=[
                    BusinessAction(verb="delete", resource_ref="entity_01", label="حذف")
                ],
                effect="deny",
                source_blocks=["B-99-99"],
                source_links=[SourceLink(block_id="B-99-99", relation="primary")],
            ),
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-01-02",
                disposition="has_rules",
                rule_refs=["rule_01"],
                semantic_review="not_required",
            ),
            BlockCoverage(
                block_id="B-01-03",
                disposition="non_security",
                reason_code="GENERAL_OVERVIEW",
                reason="معرفی کلی",
                semantic_review="not_required",
            ),
        ],
    )

    result = normalize_and_validate_payload(payload, blocks, section_id="s01")

    assert [c.local_id for c in result.payload.cards] == ["rule_01"]
    assert any("rule_bad" in err for err in result.errors)
    cov_by_id = {c.block_id: c for c in result.payload.block_coverage}
    assert cov_by_id["B-01-01"].disposition == "context_only"
    assert cov_by_id["B-01-03"].semantic_review == "pending"
    assert cov_by_id["B-01-04"].disposition == "unresolved"
    assert cov_by_id["B-01-04"].reason_code == "EXTRACTION_FAILED"
