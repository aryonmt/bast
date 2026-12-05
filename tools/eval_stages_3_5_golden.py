"""Offline evaluator for stages 3-5 against human-labeled golden rule benchmarks.

Usage:
    uv run python tools/eval_stages_3_5_golden.py \
        --run-dir runs/<run_id> \
        --golden tests/fixtures/eval/stages_3_5/03_real_estate_golden.json
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from bast_agent.domain.evidence import EvidenceSpan
from bast_agent.kernel.hashing import HASH_PREFIX, sha256_hex

_EVIDENCE_SPANS = TypeAdapter(list[EvidenceSpan])


def _load_artifact(run_dir: Path, logical_name: str) -> tuple[dict[str, Any] | None, Path | None]:
    direct = run_dir / logical_name
    if direct.exists():
        return json.loads(direct.read_text(encoding="utf-8")), direct
    outputs = run_dir / "outputs"
    pattern = re.compile(rf"^(?:\d+[-_])?{re.escape(logical_name)}$")
    if outputs.is_dir():
        for path in sorted(outputs.iterdir()):
            if pattern.match(path.name):
                return json.loads(path.read_text(encoding="utf-8")), path
    return None, None


def _check_identity(
    document_hash: str, model: dict[str, Any] | None, matrix: dict[str, Any] | None
) -> None:
    for name, artifact in (("semantic model", model), ("matrix", matrix)):
        if artifact is not None and artifact.get("document_hash") != document_hash:
            msg = f"{name} document_hash differs from the golden labels"
            raise ValueError(msg)
    if model is not None and matrix is not None:
        for field in ("run_id", "snapshot_id"):
            if not model.get(field) or model[field] != matrix.get(field):
                msg = f"semantic model and matrix do not share the same {field}"
                raise ValueError(msg)


def _relevance_status(expected: str | None, observed: list[str], *, has_evidence: bool) -> str:
    if expected is None:
        return "not_labeled"
    if not has_evidence:
        return "missing_evidence"
    return "matched" if expected in observed else "mismatch"


def _matrix_evidence_counts(
    matrix: dict[str, Any], source: dict[str, Any]
) -> tuple[Counter[str], int]:
    for field in ("run_id", "document_hash"):
        if not matrix.get(field) or matrix[field] != source.get(field):
            msg = f"matrix and source blocks do not share the same {field}"
            raise ValueError(msg)
    blocks = source["blocks"]
    index = {
        block["id"]: (f"{HASH_PREFIX}{sha256_hex(block['text'])}", len(block["text"]))
        for block in blocks
    }
    if len(index) != len(blocks):
        msg = "source contains duplicate block IDs"
        raise ValueError(msg)

    counts: Counter[str] = Counter()
    invalid = 0
    for claim in matrix["claims"]:
        try:
            spans = _EVIDENCE_SPANS.validate_python(claim.get("evidence"), strict=True)
        except ValidationError:
            invalid += 1
            continue
        if spans and all(
            span.block_id in index
            and span.evidence_hash == index[span.block_id][0]
            and 0 <= span.start < span.end <= index[span.block_id][1]
            for span in spans
        ):
            counts.update({span.block_id for span in spans})
        else:
            invalid += 1
    return counts, invalid


def evaluate_run(run_dir: Path, golden_path: Path) -> dict[str, Any]:
    """Compare local analysis artifacts with the golden rules."""
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    semantic_model, sm_path = _load_artifact(run_dir, "semantic_model.json")
    matrix, mx_path = _load_artifact(run_dir, "matrix.json")
    _check_identity(golden["document_hash"], semantic_model, matrix)
    blocks, _ = _load_artifact(run_dir, "blocks.json")
    verified, invalid = (
        _matrix_evidence_counts(matrix, blocks)
        if matrix is not None and blocks is not None
        else (None, None)
    )

    claims = (
        semantic_model.get("snapshot", {}).get("claims", []) if semantic_model is not None else []
    )
    compiled_ids = {
        item["claim_id"]
        for item in (matrix.get("dispositions", []) if matrix else [])
        if item.get("disposition") == "compiled"
    }

    by_block: dict[str, list[dict[str, Any]]] = {}
    for claim in claims:
        for block_id in dict.fromkeys(ref["block_id"] for ref in claim.get("evidence", [])):
            by_block.setdefault(block_id, []).append(claim)

    rule_rows: list[dict[str, Any]] = []
    for rule in golden["rules"]:
        matched = by_block.get(rule["block_id"], [])
        structured = [c for c in matched if c.get("encoding_status") == "structured"]
        supported = [c for c in matched if c.get("semantic_status") == "supported"]
        compiled = [c for c in matched if c.get("claim_id") in compiled_ids]
        expected_relevance = rule.get("expected_relevance")
        observed_relevance = sorted(
            {value for c in matched if isinstance(value := c.get("relevance"), str)}
        )
        rule_rows.append(
            {
                "rule_id": rule["rule_id"],
                "block_id": rule["block_id"],
                "has_evidence_claim": bool(matched),
                "claim_count": len(matched),
                "structured_drafts": len(structured),
                "supported_claims": len(supported),
                "compiled_in_matrix": len(compiled),
                "verified_matrix_claims": verified[rule["block_id"]]
                if verified is not None
                else None,
                "expected_relevance": expected_relevance,
                "observed_relevance": observed_relevance,
                "relevance_status": _relevance_status(
                    expected_relevance, observed_relevance, has_evidence=bool(matched)
                ),
                "critical_queries_defined": len(rule.get("critical_queries", [])),
            }
        )

    total = len(rule_rows)
    return {
        "system_id": golden["system_id"],
        "run_dir": str(run_dir),
        "semantic_model_path": str(sm_path) if sm_path else None,
        "matrix_path": str(mx_path) if mx_path else None,
        "document_hash_expected": golden["document_hash"],
        "document_hash_actual": semantic_model.get("document_hash") if semantic_model else None,
        "has_semantic_model": semantic_model is not None,
        "has_matrix": matrix is not None,
        "matrix_global_incomplete": matrix.get("global_incomplete") if matrix else None,
        "summary": {
            "total_golden_rules": total,
            "rules_with_evidence_claim": sum(r["has_evidence_claim"] for r in rule_rows),
            "rules_with_structured_draft": sum(r["structured_drafts"] > 0 for r in rule_rows),
            "rules_supported_by_review": sum(r["supported_claims"] > 0 for r in rule_rows),
            "rules_compiled_in_matrix": sum(r["compiled_in_matrix"] > 0 for r in rule_rows),
            "rules_with_verified_matrix_evidence": (
                sum(r["verified_matrix_claims"] > 0 for r in rule_rows)
                if verified is not None
                else None
            ),
            "matrix_claims_with_unverifiable_evidence": invalid,
            "rules_with_relevance_mismatch": sum(
                r["relevance_status"] == "mismatch" for r in rule_rows
            ),
            "total_critical_queries": sum(r["critical_queries_defined"] for r in rule_rows),
        },
        "rules": rule_rows,
    }


def main() -> None:
    """Show evaluation results and optionally save them as JSON."""
    parser = argparse.ArgumentParser(
        description="Evaluate stages 3-5 outputs against golden labels."
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    try:
        result = evaluate_run(args.run_dir, args.golden)
    except ValueError as exc:
        parser.error(str(exc))
    s = result["summary"]
    print(f"System: {result['system_id']}")
    if not result["has_semantic_model"]:
        print(
            f"  [!] semantic_model.json NOT FOUND under {args.run_dir}"
            f" (or {args.run_dir / 'outputs'})"
        )
    else:
        print(f"  Loaded semantic_model: {result['semantic_model_path']}")
    print(f"  Evidence coverage : {s['rules_with_evidence_claim']} / {s['total_golden_rules']}")
    print(f"  Structured drafts : {s['rules_with_structured_draft']} / {s['total_golden_rules']}")
    print(f"  Supported (S4)    : {s['rules_supported_by_review']} / {s['total_golden_rules']}")
    print(f"  Compiled (S5)     : {s['rules_compiled_in_matrix']} / {s['total_golden_rules']}")
    verified = s["rules_with_verified_matrix_evidence"]
    if verified is None:
        print("  Matrix evidence   : unmeasured (matrix or blocks missing)")
    else:
        print(f"  Matrix evidence   : {verified} / {s['total_golden_rules']}")
        print(f"  Unverifiable claims: {s['matrix_claims_with_unverifiable_evidence']}")
    print(
        f"  Critical queries listed: {s['total_critical_queries']}\n"
        f"  Relevance mismatches   : {s['rules_with_relevance_mismatch']}"
    )
    for r in result["rules"]:
        print(
            f"    {r['rule_id']} ({r['block_id']}): "
            f"claims={r['claim_count']} structured={r['structured_drafts']} "
            f"supported={r['supported_claims']} compiled={r['compiled_in_matrix']} "
            f"relevance={r['relevance_status']}"
        )
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved report to {args.out}")


if __name__ == "__main__":
    main()
