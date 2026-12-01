"""Conservation and identity checks for the stage 3 intake."""

import json

import pytest

from bast_agent.domain.structural_model import OverrideOutcome
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.doc_analysis.intake_overrides import build_override_directives

pytestmark = pytest.mark.unit


def test_intake_preserves_duplicate_and_malformed_candidate_occurrences() -> None:
    blocks = {
        "schema_version": "1.1",
        "run_id": "r",
        "document_hash": "h",
        "blocks": [{"id": "b1", "type": "paragraph"}, {"id": "b2", "type": "heading"}],
    }
    model = {
        "schema_version": "1.0",
        "run_id": "r",
        "document_hash": "h",
        "cards": [
            {"local_id": "same", "source_blocks": ["b1"]},
            {"local_id": "same", "source_blocks": ["missing"]},
            None,
        ],
    }
    result = build_intake("r", json.dumps(blocks), json.dumps(model))
    assert [row.block_id for row in result.blocks] == ["b1", "b2"]
    assert len(result.candidates) == 3
    assert len({row.candidate_id for row in result.candidates}) == 3
    assert result.candidates[2].quarantined
    assert result.candidates[1].unknown_blocks == ("missing",)
    assert "duplicate_local_id" in result.candidates[1].diagnostics
    assert "invalid_candidate" in result.candidates[0].diagnostics


def test_intake_rejects_duplicate_source_ids_and_wrong_run() -> None:
    blocks = {
        "schema_version": "1.1",
        "run_id": "r",
        "document_hash": "h",
        "blocks": [{"id": "b1", "type": "paragraph"}, {"id": "b1", "type": "paragraph"}],
    }
    model = {"schema_version": "1.0", "run_id": "r", "document_hash": "h"}
    with pytest.raises(Stage3DocumentMismatchError):
        build_intake("r", json.dumps(blocks), json.dumps(model))
    blocks["blocks"] = [{"id": "b1", "type": "paragraph"}]
    with pytest.raises(Stage3DocumentMismatchError):
        build_intake("other", json.dumps(blocks), json.dumps(model))


def test_coverage_hints_remain_pending_and_duplicate_hints_are_audited() -> None:
    blocks = {
        "schema_version": "1.1",
        "run_id": "r",
        "document_hash": "h",
        "blocks": [{"id": "b1", "type": "paragraph"}, {"id": "b2", "type": "paragraph"}],
    }
    model = {
        "schema_version": "1.0",
        "run_id": "r",
        "document_hash": "h",
        "block_coverage": [
            {"block_id": "b1", "disposition": "has_rules"},
            {"block_id": "b1", "disposition": "context_only"},
            {"block_id": "orphan", "disposition": "context_only"},
        ],
    }
    result = build_intake("r", json.dumps(blocks), json.dumps(model))
    assert result.blocks[0].coverage_hint_ids == tuple(
        c.candidate_id for c in result.candidates[:2]
    )
    assert result.blocks[0].review_status == "pending"
    assert result.blocks[1].coverage_hint_ids == ()
    assert "duplicate_coverage" in result.candidates[1].diagnostics
    assert result.candidates[2].unknown_blocks == ("orphan",)


def test_override_lineage_tracks_replacement_and_later_disable() -> None:
    blocks = {"schema_version": "1.1", "run_id": "r", "document_hash": "h", "blocks": []}
    model = {
        "schema_version": "1.0",
        "run_id": "r",
        "document_hash": "h",
        "cards": [{"local_id": "r1"}],
    }
    intake = build_intake("r", json.dumps(blocks), json.dumps(model))
    outcomes = (
        OverrideOutcome(index=0, action="replace", applied=True),
        OverrideOutcome(index=1, action="disable", applied=True),
    )
    directives = build_override_directives(intake, outcomes, {0: 0, 1: 0}, (0,))
    assert directives[0].target_id == intake.candidates[0].candidate_id
    assert directives[0].replacement_id == directives[1].target_id
    assert directives[1].replacement_id is None
    assert directives[0].source_pointer == "rules_override.json#/0/card"
