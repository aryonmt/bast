"""Integration tests for ``StructuralCheckStage`` with ``InMemoryRunStore``."""

from __future__ import annotations

import json

import pytest

from bast_agent.domain.blocks import Block, DocumentBlocks
from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.modules.doc_analysis.s03_structural_check import StructuralCheckStage
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration

RUN_ID = "20261130T100000Z-000001"


def test_stage3_reads_stage1_stage2_and_override_and_writes_validated_artifacts() -> None:
    store = InMemoryRunStore()
    doc_blocks = DocumentBlocks(
        run_id=RUN_ID,
        document_hash="sha256:doc1",
        document_bytes=120,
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
                text="مدیر سفارش را حذف می‌کند.",
                line_start=2,
                line_end=2,
                source_start_byte=0,
                source_end_byte=100,
            ),
        ],
    )
    stage2_model = {
        "schema_version": "1.0",
        "run_id": RUN_ID,
        "document_hash": "sha256:doc1",
        "entities": [
            {
                "local_id": "entity_01",
                "name": "سفارش",
                "aliases": [],
                "description": "سفارش",
                "source_blocks": ["sec01_b02"],
            }
        ],
        "business_roles": [
            {
                "local_id": "role_01",
                "name": "مدیر",
                "aliases": [],
                "description": "مدیر",
                "source_blocks": ["sec01_b02"],
            }
        ],
        "business_fields": [],
        "cards": [
            {
                "local_id": "rule_01",
                "type": "role_permission",
                "representation": "structured",
                "actor_roles": ["role_01"],
                "business_actions": [
                    {"verb": "delete", "resource_ref": "entity_01", "label": "حذف سفارش"}
                ],
                "effect": "allow",
                "restrictions": [],
                "conditions": {"logic": "AND", "items": []},
                "source_blocks": ["sec01_b02"],
                "source_links": [{"block_id": "sec01_b02", "relation": "primary"}],
            }
        ],
        "explicit_principles": [],
        "block_coverage": [
            {"block_id": "sec01_b02", "disposition": "has_rules", "rule_refs": ["rule_01"]},
        ],
        "unresolved_items": [],
        "extraction_metadata": {
            "model": "demo",
            "model_version": "1",
            "prompt_hash": "h",
        },
    }
    store.write_json(RUN_ID, "blocks.json", doc_blocks.model_dump(mode="json"))
    store.write_json(RUN_ID, "model.json", stage2_model)

    stage = StructuralCheckStage(redact=lambda x: x)
    req = RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# test"))
    result = stage.run(req, StageContext(run_id=RUN_ID, store=store))

    assert result.stage == "s03_structural_check"
    assert [ref.name for ref in result.artifacts] == [
        "structural_model.json",
        "structural_report.md",
    ]
    assert result.summary["valid_cards"] == 1
    assert result.summary["coverage_status"] == "complete_structurally"

    out_model = json.loads(store.read_text(RUN_ID, "structural_model.json"))
    assert out_model["schema_version"] == "1.1"
    assert out_model["cards"][0]["rule_key"].startswith("R-")
    assert out_model["coverage_summary"]["auto_filled_structural"] == 1

    report = store.read_text(RUN_ID, "structural_report.md")
    assert "گزارش چک ساختاری و پوشش" in report
    assert RUN_ID in report
