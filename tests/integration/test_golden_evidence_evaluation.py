"""Verify that offline evidence counts are tied to the correct document and snapshot."""

import json
from pathlib import Path

import pytest
from tools.eval_stages_3_5_golden import evaluate_run

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("artifact", "field"),
    [
        ("semantic_model.json", "document_hash"),
        ("matrix.json", "document_hash"),
        ("matrix.json", "snapshot_id"),
        ("matrix.json", "run_id"),
    ],
)
def test_evaluation_rejects_mismatched_identity(tmp_path: Path, artifact: str, field: str) -> None:
    identity = {"run_id": "run-a", "document_hash": "document-a", "snapshot_id": "snapshot-a"}
    golden = {"system_id": "example", "document_hash": identity["document_hash"], "rules": []}
    golden_path = tmp_path / "golden.json"
    golden_path.write_text(json.dumps(golden), encoding="utf-8")
    for name in ("semantic_model.json", "matrix.json"):
        data = identity | ({field: "different"} if name == artifact else {})
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match=field):
        evaluate_run(tmp_path, golden_path)


def test_evaluation_counts_one_claim_per_block_even_with_multiple_spans(tmp_path: Path) -> None:
    golden = {
        "system_id": "example",
        "document_hash": "document-a",
        "rules": [{"rule_id": "R1", "block_id": "B1"}],
    }
    claim = {"claim_id": "C1", "evidence": [{"block_id": "B1"}, {"block_id": "B1"}]}
    model = {"document_hash": "document-a", "snapshot": {"claims": [claim]}}
    golden_path = tmp_path / "golden.json"
    golden_path.write_text(json.dumps(golden), encoding="utf-8")
    (tmp_path / "semantic_model.json").write_text(json.dumps(model), encoding="utf-8")

    result = evaluate_run(tmp_path, golden_path)

    assert result["rules"][0]["claim_count"] == 1


@pytest.mark.parametrize(
    ("expected_relevance", "observed_relevance", "status"),
    [
        ("permission", "other", "mismatch"),
        ("other", "other", "matched"),
        ("permission", None, "missing_evidence"),
        (None, "other", "not_labeled"),
    ],
)
def test_evaluation_reports_relevance_separately_from_evidence_coverage(
    tmp_path: Path, expected_relevance: str | None, observed_relevance: str | None, status: str
) -> None:
    rule = {"rule_id": "R1", "block_id": "B1"}
    if expected_relevance is not None:
        rule["expected_relevance"] = expected_relevance
    labels = {"system_id": "example", "document_hash": "document-a", "rules": [rule]}
    claim = {"claim_id": "C1", "relevance": observed_relevance, "evidence": [{"block_id": "B1"}]}
    model = {
        "document_hash": "document-a",
        "snapshot": {"claims": [claim] if observed_relevance else []},
    }
    labels_path = tmp_path / "golden.json"
    labels_path.write_text(json.dumps(labels), encoding="utf-8")
    (tmp_path / "semantic_model.json").write_text(json.dumps(model), encoding="utf-8")

    result = evaluate_run(tmp_path, labels_path)

    assert result["rules"][0]["relevance_status"] == status
    assert result["rules"][0]["has_evidence_claim"] == (observed_relevance is not None)
    assert result["summary"]["rules_with_relevance_mismatch"] == int(status == "mismatch")
