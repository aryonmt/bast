"""Frozen intake must identify precisely the source bytes supplied to review."""

import json

import pytest

from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


def test_load_rejects_changed_source_and_unmodified_intake() -> None:
    store = InMemoryRunStore()
    blocks = {
        "schema_version": "1.1",
        "run_id": RUN_ID,
        "document_hash": "h",
        "document_bytes": 1,
        "unicode_policy_version": "1",
        "blocks": [],
    }
    model = {"schema_version": "1.0", "run_id": RUN_ID, "document_hash": "h"}
    store.write_json(RUN_ID, "blocks.json", blocks)
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    context = StageContext(run_id=RUN_ID, store=store)
    assert load_analysis_inputs(context).blocks.run_id == RUN_ID
    store.write_text(RUN_ID, "model.json", json.dumps({**model, "cards": []}))
    with pytest.raises(Stage3DocumentMismatchError, match="digest"):
        load_analysis_inputs(context)


def test_load_rejects_forged_candidate_ledger() -> None:
    store = InMemoryRunStore()
    blocks = {
        "schema_version": "1.1",
        "run_id": RUN_ID,
        "document_hash": "h",
        "document_bytes": 1,
        "unicode_policy_version": "1",
        "blocks": [],
    }
    model = {"schema_version": "1.0", "run_id": RUN_ID, "document_hash": "h", "cards": [None]}
    store.write_json(RUN_ID, "blocks.json", blocks)
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(
        RUN_ID,
        "analysis_intake.json",
        intake.model_copy(update={"candidates": ()}).model_dump(mode="json"),
    )
    with pytest.raises(Stage3DocumentMismatchError, match="ledger"):
        load_analysis_inputs(StageContext(run_id=RUN_ID, store=store))


def test_load_rejects_override_changed_after_intake() -> None:
    store = InMemoryRunStore()
    blocks = {
        "schema_version": "1.1",
        "run_id": RUN_ID,
        "document_hash": "h",
        "document_bytes": 1,
        "unicode_policy_version": "1",
        "blocks": [],
    }
    model = {"schema_version": "1.0", "run_id": RUN_ID, "document_hash": "h"}
    store.write_json(RUN_ID, "blocks.json", blocks)
    store.write_json(RUN_ID, "model.json", model)
    store.write_text(RUN_ID, "rules_override.json", "[]")
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    intake = intake.model_copy(update={"override_digest": f"sha256:{sha256_hex('[]')}"})
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    store.write_text(RUN_ID, "rules_override.json", "[{}]")
    with pytest.raises(Stage3DocumentMismatchError, match="override digest"):
        load_analysis_inputs(StageContext(run_id=RUN_ID, store=store))
