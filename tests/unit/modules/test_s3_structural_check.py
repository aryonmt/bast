"""Unit tests for stage 3 (``s03_structural_check``) covering all 10 acceptance criteria."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from src.domain.blocks import Block, DocumentBlocks
from src.kernel.errors import Stage3DocumentMismatchError
from src.modules.doc_analysis.s3_structural_check import validate_business_model
from src.modules.doc_analysis.s3_structural_report import render_structural_report_fa

pytestmark = pytest.mark.unit


def test_base_identifier_with_trailing_newline_is_rejected() -> None:
    model = _base_model()
    model["entities"][0]["local_id"] = "entity_01\n"
    result = validate_business_model(_make_blocks(), model)
    assert result.entities[0]["validation_status"] == "rejected"


@pytest.mark.parametrize(
    ("index", "field", "value"),
    [
        (0, "restrictions", [{"axis": "actor_allowlist"}]),
        (1, "actions", [""]),
        (1, "fields", {"mode": "all", "field_refs": ["missing"]}),
    ],
)
def test_incomplete_restrictions_and_inactive_field_references_are_rejected(index, field, value):
    model = _base_model()
    model["cards"][index][field] = value
    result = validate_business_model(_make_blocks(), model)
    assert result.cards[index]["validation_status"] == "rejected"


def test_text_only_card_requires_a_meaningful_review_flag() -> None:
    model = _base_model()
    model["cards"][0].update(
        {
            "representation": "text_only",
            "unstructured_summary": "needs review",
            "review_flags": [" "],
            "uncertainties": [],
        }
    )
    result = validate_business_model(_make_blocks(), model)
    assert result.cards[0]["validation_status"] == "rejected"


@pytest.mark.parametrize(
    ("card_index", "field", "value"),
    [
        (0, "actor_roles", [{}]),
        (0, "restrictions", None),
        (0, "effect", []),
        (0, "type", {}),
        (0, "source_blocks", None),
        (0, "source_links", [{"block_id": "sec01_b02", "relation": []}]),
        (1, "scope", {"kind": []}),
        (1, "actions", [None]),
        (3, "from_state", None),
        (4, "applies_to_rule_refs", [{}]),
        (4, "conditions", {"items": [{"kind": "role_in", "actor_roles": [{}]}]}),
        (5, "value", float("inf")),
        (6, "declared_severity", {}),
    ],
)
def test_malformed_nested_card_is_rejected_without_aborting_siblings(
    card_index: int, field: str, value: object
) -> None:
    model = _base_model()
    model["cards"][card_index][field] = value
    result = validate_business_model(_make_blocks(), model)
    assert result.cards[card_index]["validation_status"] == "rejected"
    assert any(c["validation_status"] == "valid" for c in result.cards)
    assert "موارد ردشده" in render_structural_report_fa(result)


@pytest.mark.parametrize("field", ["subject_ref", "invariant"])
def test_malformed_principle_statement_is_rejected(field: str) -> None:
    model = _base_model()
    model["explicit_principles"][0]["statement"][field] = []
    result = validate_business_model(_make_blocks(), model)
    assert result.explicit_principles[0]["validation_status"] == "rejected"


def test_override_disable_rejects_cards_that_reference_disabled_rule() -> None:
    result = validate_business_model(
        _make_blocks(),
        _base_model(),
        [{"action": "disable", "target_local_id": "rule_01", "reason": "withdrawn"}],
    )
    assert result.cards[0]["validation_status"] == "disabled_by_override"
    for index in (4, 5):
        assert result.cards[index]["validation_status"] == "rejected"
        assert result.cards[index]["rule_key"] is None


def test_blank_unresolved_coverage_reason_uses_fallback() -> None:
    model = _base_model()
    model["block_coverage"][1] = {
        "block_id": "sec01_b02",
        "disposition": "unresolved",
        "reason": "   ",
    }
    result = validate_business_model(_make_blocks(), model)
    assert result.block_coverage[1].reason


@pytest.mark.parametrize(
    "condition",
    [
        {"kind": "state_in", "resource_ref": "entity_01"},
        {"kind": "state_in", "resource_ref": "entity_01", "states": []},
        {"kind": "owner_relation", "resource_ref": "entity_01"},
        {"kind": "role_in", "actor_roles": []},
    ],
)
def test_incomplete_condition_cannot_be_a_valid_constraint(condition: dict[str, Any]) -> None:
    model = _base_model()
    model["cards"][4]["conditions"]["items"] = [condition]
    result = validate_business_model(_make_blocks(), model)
    assert result.cards[4]["validation_status"] == "rejected"


def test_report_escapes_unsupported_override_action() -> None:
    result = validate_business_model(
        _make_blocks(), _base_model(), [{"action": "`\n<script>alert(1)</script>"}]
    )
    report = render_structural_report_fa(result)
    assert "(`<script>alert(1)</script>`):" in report
    assert "\n<script>" not in report


def _make_blocks() -> DocumentBlocks:
    return DocumentBlocks(
        run_id="run-001",
        document_hash="sha256:abc",
        document_bytes=512,
        leading_bom_removed=False,
        unicode_policy_version="1.0",
        blocks=[
            Block(
                id="sec01_b01",
                section_no="1",
                block_no="1",
                type="heading",
                structural=True,
                text="بخش اول",
                line_start=1,
                line_end=1,
                source_start_byte=0,
                source_end_byte=100,
            ),
            Block(
                id="sec01_b02",
                section_no="1",
                block_no="2",
                type="paragraph",
                structural=False,
                text="مدیر می‌تواند سفارش را تایید کند.",
                line_start=2,
                line_end=2,
                source_start_byte=0,
                source_end_byte=100,
            ),
            Block(
                id="sec01_b03",
                section_no="1",
                block_no="3",
                type="paragraph",
                structural=False,
                text="کاربر عادی فقط سفارش‌های خودش را می‌بیند.",
                line_start=3,
                line_end=3,
                source_start_byte=0,
                source_end_byte=100,
            ),
            Block(
                id="sec01_b04",
                section_no="1",
                block_no="4",
                type="paragraph",
                structural=False,
                text="حداکثر مبلغ تخفیف ۵۰۰۰۰۰ تومان است.",
                line_start=4,
                line_end=4,
                source_start_byte=0,
                source_end_byte=100,
            ),
        ],
    )


def _base_model() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "run_id": "run-001",
        "document_hash": "sha256:abc",
        "entities": [
            {
                "local_id": "entity_01",
                "name": "سفارش",
                "aliases": [],
                "description": "سفارش خرید",
                "source_blocks": ["sec01_b02"],
            },
            {
                "local_id": "entity_02",
                "name": "حساب بانکی",
                "aliases": [],
                "description": "حساب",
                "source_blocks": ["sec01_b03"],
            },
        ],
        "business_roles": [
            {
                "local_id": "role_01",
                "name": "مدیر",
                "aliases": [],
                "description": "مدیر سیستم",
                "source_blocks": ["sec01_b02"],
            },
            {
                "local_id": "role_02",
                "name": "کاربر عادی",
                "aliases": [],
                "description": "مشتری",
                "source_blocks": ["sec01_b03"],
            },
        ],
        "business_fields": [
            {
                "local_id": "field_01",
                "entity_ref": "entity_01",
                "name": "مبلغ تخفیف",
                "aliases": [],
                "description": "تخفیف سفارش",
                "source_blocks": ["sec01_b04"],
            },
            {
                "local_id": "field_02",
                "entity_ref": "entity_01",
                "name": "مالک سفارش",
                "aliases": [],
                "description": "شناسه کاربر",
                "source_blocks": ["sec01_b03"],
            },
            {
                "local_id": "field_03",
                "entity_ref": "entity_02",
                "name": "شماره شبا",
                "aliases": [],
                "description": "شبا",
                "source_blocks": ["sec01_b03"],
            },
        ],
        "cards": [
            {
                "local_id": "rule_01",
                "type": "role_permission",
                "representation": "structured",
                "actor_roles": ["role_01"],
                "business_actions": [
                    {"verb": "approve", "resource_ref": "entity_01", "label": "تایید سفارش"}
                ],
                "effect": "allow",
                "restrictions": [],
                "conditions": {"logic": "AND", "items": []},
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
            {
                "local_id": "rule_02",
                "type": "data_scope_permission",
                "representation": "structured",
                "actor_roles": ["role_02"],
                "resource_ref": "entity_01",
                "actions": ["read"],
                "effect": "allow",
                "scope": {"kind": "owned_by_actor", "detail": None},
                "fields": {"mode": "allowlist", "field_refs": ["field_01"]},
                "source_blocks": ["sec01_b03"],
                "source_links": [{"block_id": "sec01_b03", "relation": "primary"}],
            },
            {
                "local_id": "rule_03",
                "type": "ownership",
                "representation": "structured",
                "resource_ref": "entity_01",
                "owner_relation": {"owner_field_ref": "field_02", "owner_kind": "user"},
                "source_blocks": ["sec01_b03"],
                "source_links": [{"block_id": "sec01_b03", "relation": "primary"}],
            },
            {
                "local_id": "rule_04",
                "type": "workflow_transition",
                "representation": "structured",
                "resource_ref": "entity_01",
                "from_state": "draft",
                "to_state": "approved",
                "business_action": {
                    "verb": "approve",
                    "resource_ref": "entity_01",
                    "label": "تایید سفارش",
                },
                "actor_roles": ["role_01"],
                "transition_effect": "allow",
                "conditions": {"logic": "AND", "items": []},
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
            {
                "local_id": "rule_05",
                "type": "operation_constraint",
                "representation": "structured",
                "business_action": {
                    "verb": "approve",
                    "resource_ref": "entity_01",
                    "label": "تایید سفارش",
                },
                "conditions": {
                    "logic": "AND",
                    "items": [
                        {"kind": "state_in", "resource_ref": "entity_01", "states": ["draft"]}
                    ],
                },
                "applies_to_rule_refs": ["rule_01"],
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
            {
                "local_id": "rule_06",
                "type": "numeric_limit",
                "representation": "structured",
                "target": {
                    "kind": "resource_field",
                    "resource_ref": "entity_01",
                    "field_ref": "field_01",
                    "business_action": None,
                },
                "operator": "lte",
                "value": 500000,
                "unit": "IRR",
                "aggregation": "per_request",
                "period": None,
                "applies_to_rule_refs": ["rule_01"],
                "source_blocks": ["sec01_b04"],
                "source_links": [{"block_id": "sec01_b04", "relation": "primary"}],
            },
            {
                "local_id": "rule_07",
                "type": "sensitive_operation",
                "representation": "structured",
                "business_action": {
                    "verb": "approve",
                    "resource_ref": "entity_01",
                    "label": "تایید سفارش",
                },
                "sensitivity": {"category": "financial", "business_impact": "خسارت مالی"},
                "declared_severity": "high",
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
        ],
        "explicit_principles": [
            {
                "local_id": "principle_01",
                "kind": "prohibition",
                "statement": {
                    "subject_ref": "role_02",
                    "invariant": "دسترسی به سفارش دیگران ممنوع",
                },
                "scope": {"resource_ref": "entity_01", "actor_refs": ["role_02"]},
                "source_blocks": ["sec01_b03"],
                "uncertainties": [],
            }
        ],
        "block_coverage": [
            {"block_id": "sec01_b01", "disposition": "context_only"},
            {
                "block_id": "sec01_b02",
                "disposition": "has_rules",
                "rule_refs": ["rule_01", "rule_04", "rule_05", "rule_07"],
            },
            {
                "block_id": "sec01_b03",
                "disposition": "has_rules",
                "rule_refs": ["rule_02", "rule_03"],
                "principle_refs": ["principle_01"],
            },
            {"block_id": "sec01_b04", "disposition": "has_rules", "rule_refs": ["rule_06"]},
        ],
        "unresolved_items": [],
        "extraction_metadata": {
            "model": "test-model",
            "model_version": "1",
            "prompt_hash": "abc",
        },
    }


def test_1_all_seven_card_types_valid_and_get_stable_ids() -> None:
    res = validate_business_model(_make_blocks(), _base_model())
    assert res.structural_validation.valid_cards == 7
    assert res.structural_validation.rejected_cards == 0
    assert res.structural_validation.valid_principles == 1
    assert res.coverage_summary.unresolved == 0
    for card in res.cards:
        assert card["validation_status"] == "valid"
        assert card["rule_key"].startswith("R-")
        assert card["rule_version"].startswith("v-")
        assert card["origin"] == "extracted"
    assert res.explicit_principles[0]["principle_key"].startswith("P-")


def test_2_unknown_block_id_isolates_only_broken_card() -> None:
    model = _base_model()
    model["cards"][0]["source_blocks"] = ["sec99_b99"]
    model["cards"][0]["source_links"] = [{"block_id": "sec99_b99", "relation": "primary"}]
    res = validate_business_model(_make_blocks(), model)
    assert res.cards[0]["validation_status"] == "rejected"
    assert any(e["code"] == "UNKNOWN_BLOCK_ID" for e in res.cards[0]["validation_errors"])
    assert res.cards[0]["rule_key"] is None
    assert res.structural_validation.valid_cards == 4
    assert res.structural_validation.rejected_cards == 3


def test_3_plain_name_and_wrong_entity_field_trigger_broken_reference() -> None:
    model = _base_model()
    model["cards"][0]["actor_roles"] = ["مدیر"]
    model["cards"][1]["fields"] = {"mode": "allowlist", "field_refs": ["field_03"]}
    res = validate_business_model(_make_blocks(), model)
    assert res.cards[0]["validation_status"] == "rejected"
    assert any(e["code"] == "BROKEN_REFERENCE" for e in res.cards[0]["validation_errors"])
    assert res.cards[1]["validation_status"] == "rejected"
    assert any(e["code"] == "BROKEN_REFERENCE" for e in res.cards[1]["validation_errors"])


def test_4_invalid_numeric_limit_execution_count_and_orphan_rejected() -> None:
    model = _base_model()
    model["cards"][5]["target"] = {
        "kind": "execution_count",
        "resource_ref": "entity_01",
        "field_ref": "field_01",
        "business_action": None,
    }
    model["cards"][5]["applies_to_rule_refs"] = []
    res = validate_business_model(_make_blocks(), model)
    assert res.cards[5]["validation_status"] == "rejected"
    codes = {e["code"] for e in res.cards[5]["validation_errors"]}
    assert "INVALID_NUMERIC_TARGET" in codes
    assert "ORPHAN_NUMERIC_LIMIT" in codes


def test_5_split_capability_allowlist_warning_detected() -> None:
    model = _base_model()
    extra = copy.deepcopy(model["cards"][0])
    extra["local_id"] = "rule_08"
    model["cards"][0]["restrictions"] = [{"axis": "actor_capability_allowlist", "closed": True}]
    extra["restrictions"] = [{"axis": "actor_capability_allowlist", "closed": True}]
    model["cards"].append(extra)
    res = validate_business_model(_make_blocks(), model)
    assert any(w.code == "SPLIT_CAPABILITY_ALLOWLIST" for w in res.structural_validation.warnings)


def test_6_text_only_card_valid_and_missing_summary_rejected() -> None:
    model = _base_model()
    model["cards"].extend(
        [
            {
                "local_id": "rule_text_ok",
                "type": "operation_constraint",
                "representation": "text_only",
                "unstructured_summary": "قاعده‌ی پیچیده‌ی متنی",
                "review_flags": ["needs_human_review"],
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
            {
                "local_id": "rule_text_bad",
                "type": "operation_constraint",
                "representation": "text_only",
                "unstructured_summary": "",
                "review_flags": [],
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            },
        ]
    )
    res = validate_business_model(_make_blocks(), model)
    by_id = {c["local_id"]: c for c in res.cards}
    assert by_id["rule_text_ok"]["validation_status"] == "valid_text_only"
    assert by_id["rule_text_bad"]["validation_status"] == "rejected"


def test_7_missing_structural_auto_filled_and_non_structural_unresolved() -> None:
    model = _base_model()
    model["block_coverage"] = [
        c for c in model["block_coverage"] if c["block_id"] not in {"sec01_b01", "sec01_b04"}
    ]
    res = validate_business_model(_make_blocks(), model)
    cov_by_id = {c.block_id: c for c in res.block_coverage}
    assert cov_by_id["sec01_b01"].disposition == "context_only"
    assert cov_by_id["sec01_b04"].disposition == "unresolved"
    assert cov_by_id["sec01_b04"].reason_code == "MISSING_FROM_EXTRACTION"
    assert res.coverage_summary.auto_filled_structural == 1
    assert res.coverage_summary.missing_non_structural == 1
    assert res.coverage_summary.unresolved == 1


def test_8_has_rules_with_all_cards_rejected_demoted_to_all_cards_rejected() -> None:
    model = _base_model()
    model["cards"][5]["value"] = "not-a-number"
    res = validate_business_model(_make_blocks(), model)
    cov_b04 = next(c for c in res.block_coverage if c.block_id == "sec01_b04")
    assert cov_b04.disposition == "unresolved"
    assert cov_b04.reason_code == "ALL_CARDS_REJECTED"
    assert res.coverage_summary.demoted_all_cards_rejected == 1


@pytest.mark.parametrize("reason", ["A source paragraph was not extracted.", ""])
def test_context_only_block_with_an_unresolved_extraction_remains_unresolved(reason: str) -> None:
    model = _base_model()
    model["cards"] = [card for card in model["cards"] if "sec01_b04" not in card["source_blocks"]]
    model["block_coverage"][-1] = {"block_id": "sec01_b04", "disposition": "context_only"}
    model["unresolved_items"] = [
        {
            "block_ids": ["sec01_b01", "sec01_b04"],
            "section_id": None,
            "reason_code": "INSUFFICIENT_CONTEXT",
            "reason": reason,
        }
    ]

    result = validate_business_model(_make_blocks(), model)

    coverage = {item.block_id: item for item in result.block_coverage}
    assert coverage["sec01_b01"].disposition == "context_only"
    assert coverage["sec01_b04"].disposition == "unresolved"
    assert coverage["sec01_b04"].reason == (
        reason or "پوشش این بند در مرحله‌ی ۲ حل‌نشده گزارش شده است."
    )
    assert result.coverage_summary.unresolved >= 1
    assert len(result.unresolved_items) == 1


def test_9_rule_key_and_version_stability_on_value_and_block_changes() -> None:
    blocks_a = _make_blocks()
    model_a = _base_model()
    res_a = validate_business_model(blocks_a, model_a)
    card_a = next(c for c in res_a.cards if c["local_id"] == "rule_06")

    # Change numeric threshold -> rule_key stays identical, rule_version changes.
    model_b = _base_model()
    model_b["cards"][5]["value"] = 750000
    res_b = validate_business_model(blocks_a, model_b)
    card_b = next(c for c in res_b.cards if c["local_id"] == "rule_06")
    assert card_b["rule_key"] == card_a["rule_key"]
    assert card_b["rule_version"] != card_a["rule_version"]

    # Change block id & local_id only -> neither rule_key nor rule_version changes.
    blocks_c = _make_blocks()
    blocks_c.blocks[3] = blocks_c.blocks[3].model_copy(update={"id": "sec09_b99"})
    model_c = _base_model()
    model_c["business_fields"][0]["source_blocks"] = ["sec09_b99"]
    model_c["cards"][5]["local_id"] = "rule_99"
    model_c["cards"][5]["source_blocks"] = ["sec09_b99"]
    model_c["cards"][5]["source_links"] = [{"block_id": "sec09_b99", "relation": "primary"}]
    model_c["block_coverage"][3]["block_id"] = "sec09_b99"
    model_c["block_coverage"][3]["rule_refs"] = ["rule_99"]
    res_c = validate_business_model(blocks_c, model_c)
    card_c = next(c for c in res_c.cards if c["local_id"] == "rule_99")
    assert card_c["rule_key"] == card_a["rule_key"]
    assert card_c["rule_version"] == card_a["rule_version"]


def test_10_rules_override_replace_add_disable_and_broken_entry() -> None:
    model = _base_model()
    override_payload = {
        "overrides": [
            {
                "action": "replace",
                "target_local_id": "rule_06",
                "card": {**model["cards"][5], "value": 900000},
            },
            {
                "action": "add",
                "card": {
                    "local_id": "rule_override_01",
                    "type": "role_permission",
                    "representation": "structured",
                    "actor_roles": ["role_02"],
                    "business_actions": [
                        {"verb": "create", "resource_ref": "entity_01", "label": "ثبت سفارش"}
                    ],
                    "effect": "allow",
                    "restrictions": [],
                    "conditions": {"logic": "AND", "items": []},
                    "source_blocks": ["sec01_b03"],
                    "source_links": [{"block_id": "sec01_b03", "relation": "primary"}],
                },
            },
            {"action": "disable", "target_local_id": "rule_07", "reason": "تکراری است"},
            {"action": "add", "card": {"local_id": "bad_add", "type": "unknown"}},
        ]
    }
    res = validate_business_model(_make_blocks(), model, raw_override=override_payload)
    by_id = {c["local_id"]: c for c in res.cards}
    assert by_id["rule_06"]["value"] == 900000
    assert by_id["rule_06"]["origin"] == "human_override"
    assert by_id["rule_override_01"]["origin"] == "human_override"
    assert by_id["rule_07"]["validation_status"] == "disabled_by_override"
    assert len(res.override_results) == 4
    assert [o.applied for o in res.override_results] == [True, True, True, False]


def test_override_audit_keeps_positions_after_malformed_entry() -> None:
    result = validate_business_model(
        _make_blocks(),
        _base_model(),
        raw_override=[None, {"action": "disable", "target_local_id": "rule_07", "reason": "x"}],
    )
    assert [(item.index, item.applied) for item in result.override_results] == [
        (0, False),
        (1, True),
    ]


def test_override_records_original_card_slot_for_lineage() -> None:
    slots: dict[int, int] = {}
    model = _base_model()
    result = validate_business_model(
        _make_blocks(),
        model,
        raw_override=[
            {"action": "replace", "target_local_id": "rule_06", "card": model["cards"][5]},
            {"action": "disable", "target_local_id": "rule_07", "reason": "duplicate"},
        ],
        applied_slots=slots,
    )
    assert all(item.applied for item in result.override_results)
    assert slots == {0: 5, 1: 6}


def test_document_mismatch_raises_stage3_error() -> None:
    model = _base_model()
    model["document_hash"] = "sha256:different"
    with pytest.raises(Stage3DocumentMismatchError) as exc_info:
        validate_business_model(_make_blocks(), model)
    assert exc_info.value.code == "STAGE3_DOCUMENT_MISMATCH"


@pytest.mark.parametrize(
    ("detail", "expected_status", "expected_errors"),
    [
        ("سفارش‌های ثبت‌شده برای واحد خود کاربر", "valid", []),
        (None, "rejected", [("MISSING_SCOPE_DETAIL", "scope.detail")]),
        ("   ", "rejected", [("MISSING_SCOPE_DETAIL", "scope.detail")]),
    ],
)
def test_explicit_data_scope_requires_detail(
    detail: str | None, expected_status: str, expected_errors: list[tuple[str, str]]
) -> None:
    raw = _base_model()
    raw["cards"][1]["scope"] = {"kind": "explicit_condition", "detail": detail}

    model = validate_business_model(_make_blocks(), raw)

    card = next(item for item in model.cards if item["local_id"] == "rule_02")
    assert card["validation_status"] == expected_status
    assert [
        (error["code"], error["field"]) for error in card["validation_errors"]
    ] == expected_errors


def test_supporting_without_refs_warns_and_has_rules_without_cards_is_missing() -> None:
    model = _base_model()
    model["block_coverage"] = [
        {"block_id": "sec01_b02", "disposition": "supporting_only"},
        {"block_id": "sec01_b04", "disposition": "has_rules"},
    ]
    model["cards"] = []
    model["explicit_principles"] = []
    res = validate_business_model(_make_blocks(), model)
    by_bid = {c.block_id: c for c in res.block_coverage}
    assert by_bid["sec01_b02"].disposition == "context_only"
    warnings = res.structural_validation.warnings
    assert any(w.code == "SUPPORTING_WITHOUT_VALID_REFS" for w in warnings)
    assert by_bid["sec01_b04"].disposition == "unresolved"
    assert by_bid["sec01_b04"].reason_code == "MISSING_FROM_EXTRACTION"
    assert res.coverage_summary.demoted_all_cards_rejected == 0


def test_disable_override_removes_card_from_ref_index_for_subsequent_add() -> None:
    model = _base_model()
    overrides = [
        {"action": "disable", "target_local_id": "rule_01", "reason": "obsolete rule"},
        {
            "action": "add",
            "card": {
                "local_id": "rule_99",
                "type": "operation_constraint",
                "representation": "structured",
                "applies_to_rule_refs": ["rule_01"],
                "conditions": {
                    "logic": "AND",
                    "items": [{"kind": "state_predicate", "description": "must be active"}],
                },
                "source_blocks": ["sec01_b04"],
                "source_links": [{"block_id": "sec01_b04", "relation": "primary"}],
            },
        },
    ]
    res = validate_business_model(_make_blocks(), model, raw_override=overrides)
    assert res.override_results[0].applied is True
    assert res.override_results[1].applied is False
    assert any(e.code == "BROKEN_REFERENCE" for e in res.override_results[1].errors)
