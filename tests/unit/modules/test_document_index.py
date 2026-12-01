"""Whole-document lookup must retain distant source references and omissions."""

import pytest

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeCandidate
from bast_agent.domain.blocks import Block
from bast_agent.modules.doc_analysis.document_index import DocumentIndex
from bast_agent.modules.doc_analysis.symbol_inventory import (
    build_operation_inventory,
    build_symbol_inventory,
    related_sources,
)

pytestmark = pytest.mark.unit


def block(block_id: str, text: str, section: str) -> Block:
    return Block(
        id=block_id,
        type="paragraph",
        text=text,
        section_no=section,
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text),
    )


def test_lookup_finds_distant_role_definition_and_exception_in_document_order() -> None:
    blocks = [
        block("a", "کاربر شامل مشتری و مدیر است", "1"),
        block("b", "سفارش ثبت می‌شود", "2"),
        block("c", "کاربر به جز مدیر حق حذف ندارد", "7"),
    ]
    index = DocumentIndex(blocks)
    assert index.lookup(("کاربر",)) == ("a", "c")
    assert index.lookup(("مدير",)) == ("a", "c")
    assert index.lookup(("ناموجود",)) == ()
    assert index.block_ids == ("a", "b", "c")


def test_retrieval_limit_does_not_change_primary_block_inventory() -> None:
    index = DocumentIndex([block("a", "مدیر", "1"), block("b", "مدیر", "2")])
    assert index.lookup(("مدیر",), limit=1) == ("a",)
    assert index.block_ids == ("a", "b")


def test_symbols_include_candidate_origin_and_distant_exact_occurrences() -> None:
    blocks = [
        block("a", "کاربر شامل مشتری و مدیر است", "1"),
        block("b", "کاربر به جز مدیر حق حذف ندارد", "7"),
    ]
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(
                candidate_id="role1",
                kind="business_roles",
                position=0,
                local_id="role_1",
                source_blocks=("a",),
            ),
        ),
    )
    model = {"business_roles": [{"local_id": "role_1", "name": "کاربر", "aliases": []}]}
    inventory = build_symbol_inventory(intake, model, blocks)
    assert inventory[0].candidate_id == "role1"
    assert inventory[0].source_blocks == ("a",)
    assert inventory[0].occurrences == ("a", "b")


def test_rule_reference_retrieves_distant_occurrences_of_its_role() -> None:
    blocks = [block("a", "کاربر سفارش را می‌بیند", "1"), block("b", "کاربر مدیر یا مشتری است", "7")]
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(
                candidate_id="role",
                kind="business_roles",
                position=0,
                local_id="role_1",
                source_blocks=("a",),
            ),
            IntakeCandidate(candidate_id="rule", kind="cards", position=0, source_blocks=("a",)),
        ),
    )
    model = {
        "business_roles": [{"local_id": "role_1", "name": "کاربر"}],
        "cards": [{"actor_roles": ["role_1"]}],
    }
    symbols = build_symbol_inventory(intake, model, blocks)
    links = related_sources(intake, model, symbols, blocks)
    assert links["rule"] == ("a", "b")


def test_operation_inventory_preserves_action_state_and_resource_references() -> None:
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(candidate_id="rule", kind="cards", position=0, source_blocks=("a",)),
        ),
    )
    model = {
        "cards": [
            {
                "business_actions": [{"verb": "approve", "resource_ref": "entity_1"}],
                "conditions": {"items": [{"kind": "state_in", "states": ["submitted"]}]},
            }
        ]
    }
    records = build_operation_inventory(intake, model)
    assert {(item.kind, item.value) for item in records} == {
        ("action", "approve"),
        ("resource_ref", "entity_1"),
        ("state", "submitted"),
    }
    assert all(item.candidate_id == "rule" and item.source_blocks == ("a",) for item in records)
