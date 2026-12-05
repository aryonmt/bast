"""Verify that offline evidence counts are tied to the correct document and snapshot."""

import json
from pathlib import Path

import pytest
from tools.eval_stages_3_5_golden import evaluate_run

from bast_agent.kernel.hashing import sha256_hex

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


@pytest.mark.parametrize(
    "damage", [None, "hash", "empty_span", "missing_block", "too_long", "no_evidence"]
)
def test_matrix_coverage_requires_resolvable_matrix_evidence(
    tmp_path: Path, damage: str | None
) -> None:
    identity = {"run_id": "run-a", "document_hash": "document-a", "snapshot_id": "snapshot-a"}
    text = "قاعدهٔ نمونه"
    span = {
        "block_id": "B1",
        "start": 0,
        "end": len(text),
        "evidence_hash": f"sha256:{sha256_hex(text)}",
    }
    damaged: dict[str | None, dict[str, object]] = {
        "hash": {"evidence_hash": "sha256:wrong"},
        "empty_span": {"end": 0},
        "missing_block": {"block_id": "B3"},
        "too_long": {"end": len(text) + 1},
    }
    artifacts = {
        "golden.json": identity
        | {
            "system_id": "example",
            "rules": [
                {"rule_id": "R1", "block_id": "B1"},
                {"rule_id": "R2", "block_id": "B2"},
            ],
        },
        "blocks.json": identity | {"blocks": [{"id": "B1", "text": text}]},
        "semantic_model.json": identity
        | {
            "snapshot": {
                "claims": [
                    {"claim_id": "C1", "evidence": [{"block_id": "B2"}]},
                ]
            }
        },
        "matrix.json": identity
        | {
            "claims": [
                {
                    "claim_id": "C1",
                    "evidence": (
                        [] if damage == "no_evidence" else [span, span | damaged.get(damage, {})]
                    ),
                }
            ],
            "dispositions": [{"claim_id": "C1", "disposition": "compiled"}],
        },
    }
    for name, artifact in artifacts.items():
        (tmp_path / name).write_text(json.dumps(artifact), encoding="utf-8")

    result = evaluate_run(tmp_path, tmp_path / "golden.json")

    assert [row["verified_matrix_claims"] for row in result["rules"]] == [int(damage is None), 0]
    assert result["summary"]["rules_with_verified_matrix_evidence"] == int(damage is None)
    assert result["summary"]["matrix_claims_with_unverifiable_evidence"] == int(damage is not None)


@pytest.mark.parametrize("field", ["run_id", "document_hash"])
def test_matrix_evidence_rejects_blocks_from_another_run(tmp_path: Path, field: str) -> None:
    identity = {"run_id": "run-a", "document_hash": "document-a"}
    artifacts = {
        "golden.json": identity | {"system_id": "example", "rules": []},
        "matrix.json": identity | {"claims": []},
        "blocks.json": identity | {"blocks": [], field: "different"},
    }
    for name, artifact in artifacts.items():
        (tmp_path / name).write_text(json.dumps(artifact), encoding="utf-8")

    with pytest.raises(ValueError, match=field):
        evaluate_run(tmp_path, tmp_path / "golden.json")


def test_matrix_evidence_without_blocks_is_unmeasured(tmp_path: Path) -> None:
    golden = {"system_id": "example", "document_hash": "document-a", "rules": []}
    (tmp_path / "golden.json").write_text(json.dumps(golden), encoding="utf-8")
    (tmp_path / "matrix.json").write_text(json.dumps(golden | {"claims": []}), encoding="utf-8")

    result = evaluate_run(tmp_path, tmp_path / "golden.json")

    assert result["summary"]["rules_with_verified_matrix_evidence"] is None
    assert result["summary"]["matrix_claims_with_unverifiable_evidence"] is None
