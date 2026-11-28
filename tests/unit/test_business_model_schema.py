"""Unit tests for stage 2 business model and rule card Pydantic schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bast_agent.domain.business_model import (
    BlockCoverage,
    BusinessModel,
    ExtractionMetadata,
)
from bast_agent.domain.cards import (
    BusinessAction,
    ConditionGroup,
    DataScope,
    DataScopePermissionCard,
    FieldScope,
    NumericLimitCard,
    NumericTarget,
    OperationConstraintCard,
    Restriction,
    RolePermissionCard,
    SourceLink,
    StateInCondition,
)


@pytest.mark.unit
def test_role_permission_card_accepts_valid_structured_rule() -> None:
    """A valid role_permission card with matching source links parses cleanly."""
    card = RolePermissionCard(
        local_id="rule_01",
        actor_roles=["role_01"],
        business_actions=[
            BusinessAction(verb="approve", resource_ref="entity_01", label="تأیید سفارش")
        ],
        effect="allow",
        restrictions=[Restriction(axis="actor_allowlist", closed=True)],
        conditions=ConditionGroup(
            items=[StateInCondition(resource_ref="entity_01", states=["submitted"])]
        ),
        source_blocks=["B-04-03"],
        source_links=[SourceLink(block_id="B-04-03", relation="primary")],
    )
    assert card.type == "role_permission"
    assert card.representation == "structured"


@pytest.mark.unit
def test_card_rejects_mismatched_source_blocks_and_links() -> None:
    """source_blocks must match the exact set of block_ids in source_links."""
    with pytest.raises(ValidationError):
        DataScopePermissionCard(
            local_id="rule_03",
            actor_roles=["role_02"],
            resource_ref="entity_01",
            actions=["read"],
            effect="allow",
            scope=DataScope(kind="owned_by_actor"),
            fields=FieldScope(mode="all", field_refs=[]),
            source_blocks=["B-03-02", "B-03-03"],
            source_links=[SourceLink(block_id="B-03-02", relation="primary")],
        )


@pytest.mark.unit
def test_numeric_limit_execution_count_forbids_field_ref() -> None:
    """execution_count limits must have field_ref=None and a business_action."""
    with pytest.raises(ValidationError):
        NumericLimitCard(
            local_id="rule_02",
            target=NumericTarget(
                kind="execution_count",
                resource_ref="entity_01",
                field_ref="field_01",
                business_action=BusinessAction(
                    verb="refund", resource_ref="entity_01", label="بازپرداخت"
                ),
            ),
            operator="lte",
            value=1,
            unit="count",
            aggregation="per_resource",
            applies_to_rule_refs=[],
            source_blocks=["B-05-01"],
            source_links=[SourceLink(block_id="B-05-01", relation="primary")],
        )


@pytest.mark.unit
def test_numeric_limit_without_rule_refs_requires_business_action() -> None:
    """A standalone numeric_limit card must specify target.business_action."""
    with pytest.raises(ValidationError):
        NumericLimitCard(
            local_id="rule_02",
            target=NumericTarget(
                kind="resource_field",
                resource_ref="entity_01",
                field_ref="field_01",
                business_action=None,
            ),
            operator="lte",
            value=10000000,
            unit="IRR",
            aggregation="per_resource",
            applies_to_rule_refs=[],
            source_blocks=["B-04-04"],
            source_links=[SourceLink(block_id="B-04-04", relation="primary")],
        )


@pytest.mark.unit
def test_text_only_card_preserves_complex_condition_flag() -> None:
    """Complex conditions are represented as text_only without forcing AND logic."""
    card = OperationConstraintCard(
        local_id="rule_09",
        representation="text_only",
        unstructured_summary="شرط شامل منطق OR و استثنای چندمرحلهای است.",
        source_blocks=["B-09-01"],
        source_links=[SourceLink(block_id="B-09-01", relation="primary")],
        review_flags=["COMPLEX_CONDITION"],
        uncertainties=["منطق شرط با ساختار AND قابل نمایش نیست."],
    )
    assert card.representation == "text_only"
    assert "COMPLEX_CONDITION" in card.review_flags


@pytest.mark.unit
def test_block_coverage_requires_reason_for_non_security_and_unresolved() -> None:
    """non_security and unresolved dispositions require both reason_code and reason."""
    with pytest.raises(ValidationError):
        BlockCoverage(
            block_id="B-08-01",
            disposition="non_security",
            semantic_review="pending",
        )

    valid = BlockCoverage(
        block_id="B-08-01",
        disposition="non_security",
        reason_code="GENERAL_OVERVIEW",
        reason="مقدمهی عمومی بدون قاعدهی امنیتی.",
        semantic_review="pending",
    )
    assert valid.semantic_review == "pending"


@pytest.mark.unit
def test_business_model_forbids_extra_fields() -> None:
    """BusinessModel rejects unknown top-level keys."""
    with pytest.raises(ValidationError):
        BusinessModel(
            run_id="r17",
            document_hash="sha256:abc",
            extraction_metadata=ExtractionMetadata(
                model="test-model",
                model_version="1.0",
                prompt_hash="sha256:def",
            ),
            unexpected_key="nope",  # type: ignore[call-arg]  # verifying extra="forbid"
        )
