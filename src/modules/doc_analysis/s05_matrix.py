"""Stage 5: deterministic permission projection and verified stage 6 package."""

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any

from src.domain.blocks import Block
from src.domain.policy import PolicyProjection
from src.domain.run import StageResult
from src.domain.semantic_model import SemanticSnapshot
from src.kernel.errors import Stage3DocumentMismatchError
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from src.modules.doc_analysis.analysis_package import publish_manifest
from src.modules.doc_analysis.policy_projection import compile_policy, field_inventory
from src.modules.stage import StageContext

STAGE_NAME = "s05_matrix"


class MatrixStage:
    """Compile reviewed claims, preserve uncertainty and publish a digest-checked handoff."""

    name = STAGE_NAME

    def __init__(self, redact: Callable[[object], object]) -> None:
        """Set the artifact redactor."""
        self.redact = redact

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Write the sparse policy matrix, then the analysis package commit marker."""
        try:
            model: dict[str, Any] = json.loads(
                ctx.store.read_bytes(ctx.run_id, "semantic_model.json")
            )
            review: dict[str, Any] = json.loads(
                ctx.store.read_bytes(ctx.run_id, "semantic_review.json")
            )
            raw_blocks: dict[str, Any] = json.loads(ctx.store.read_bytes(ctx.run_id, "blocks.json"))
            snapshot = SemanticSnapshot.model_validate(model["snapshot"])
        except (KeyError, TypeError, ValueError) as exc:
            msg = "Semantic stage artifacts are missing or invalid"
            raise Stage3DocumentMismatchError(msg) from exc
        inputs = load_analysis_inputs(ctx)
        if (
            model.get("run_id") != ctx.run_id
            or model.get("document_hash") != inputs.intake.document_hash
            or model.get("snapshot_id") != snapshot.snapshot_id
            or review.get("snapshot_id") != snapshot.snapshot_id
            or raw_blocks.get("document_hash") != inputs.intake.document_hash
        ):
            msg = "Semantic artifacts do not match the frozen document"
            raise Stage3DocumentMismatchError(msg)
        source_complete = _source_complete(review, snapshot)
        ctx.log(
            STAGE_NAME,
            f"در حال کامپایل {len(snapshot.claims)} ادعا به ماتریس دسترسی...",
            level="running",
        )
        projection = compile_policy(
            snapshot,
            source_complete=source_complete,
            source_blocks=inputs.blocks.blocks,
            field_inventory=field_inventory(inputs.model.get("business_fields")),
        )
        families = _family_readiness(projection, source_complete=source_complete)
        global_incomplete = projection.global_incomplete
        matrix = {
            "schema_version": "1.0",
            "run_id": ctx.run_id,
            "document_hash": inputs.intake.document_hash,
            "snapshot_id": snapshot.snapshot_id,
            "claims": [item.model_dump(mode="json") for item in projection.claims],
            "rule_candidates": _rule_candidates(snapshot, projection, inputs.blocks.blocks),
            "uncertainties": [item.model_dump(mode="json") for item in projection.uncertainties],
            "dispositions": [item.model_dump(mode="json") for item in projection.dispositions],
            "family_readiness": families,
        }
        matrix_ref = ctx.write_json("matrix.json", self.redact(matrix))
        ctx.log(
            STAGE_NAME,
            (
                f"ماتریس آماده شد: {len(projection.claims)} قانون، "
                f"{len(projection.uncertainties)} ابهام، {len(families)} خانواده."
            ),
            level="info",
        )
        complete = review.get("semantic_complete") is True and not global_incomplete
        manifest_ref = publish_manifest(
            ctx,
            document_hash=inputs.intake.document_hash,
            snapshot_id=snapshot.snapshot_id,
            complete=complete,
        )
        return StageResult(
            stage=self.name,
            artifacts=(matrix_ref, manifest_ref),
            summary={
                "claims": len(projection.claims),
                "complete": complete,
            },
        )


def _rule_candidates(
    snapshot: SemanticSnapshot, projection: PolicyProjection, blocks: Sequence[Block]
) -> list[dict[str, Any]]:
    source = {block.id: (f"sha256:{sha256_hex(block.text)}", len(block.text)) for block in blocks}
    dispositions = {item.claim_id: item.disposition for item in projection.dispositions}
    gaps = {item.claim_id: item for item in projection.uncertainties}
    compiled = {item.claim_id: item for item in projection.claims}
    candidates = []
    for claim in sorted(snapshot.claims, key=lambda item: item.claim_id):
        if claim.semantic_status == "unsupported" or (
            claim.kind not in {"rule", "exception"} and claim.relevance != "permission"
        ):
            continue
        if not all(
            (block := source.get(ref.block_id)) is not None
            and ref.evidence_hash == block[0]
            and 0 <= ref.start < ref.end <= block[1]
            for ref in claim.evidence
        ):
            continue
        status = dispositions.get(claim.claim_id, "unresolved")
        gap = gaps.get(claim.claim_id)
        candidate = claim.model_dump(mode="json")
        if status == "compiled":
            policy = compiled.get(claim.claim_id)
            candidate["policy"] = (
                policy.model_copy(update={"evidence": claim.evidence}).model_dump(mode="json")
                if policy is not None
                else None
            )
        elif status == "not_applicable" or (gap and gap.reason != "unresolved_semantic_claim"):
            candidate["policy"] = None
        if gap and gap.scope is not None:
            candidate["affected_scope"] = gap.scope.model_dump(mode="json")
        candidates.append(
            {
                **candidate,
                "projection_status": status,
                "review_reason": gap.reason if gap else None,
            }
        )
    return candidates


def _advisory_repair_ids(review: dict[str, Any]) -> set[str]:
    issues = review.get("remaining_issues")
    if not isinstance(issues, list):
        return set()
    return {
        issue["issue_id"]
        for issue in issues
        if isinstance(issue, dict)
        and not issue.get("dependent_scope")
        and isinstance(issue.get("issue_id"), str)
    }


def _is_accounted_unresolved(item: object, claim_ids: set[str], advisory_repairs: set[str]) -> bool:
    if not isinstance(item, str):
        return False
    if item.startswith("claim:"):
        return item.split(":", 2)[1] in claim_ids
    if item.startswith("candidate:"):
        return item.endswith(":assessed")
    if item.startswith("global_review:reviewed:"):
        return True
    if item.startswith("repair:"):
        return item.split(":", 1)[1] in advisory_repairs
    return False


def _source_complete(review: dict[str, Any], snapshot: SemanticSnapshot) -> bool:
    if review.get("coverage_complete") is not True:
        return False
    if review.get("semantic_complete") is True:
        return True
    # Claim uncertainty is represented by the compiler, including uncertainty without a scope.
    # Unfinished source windows or unaccounted review findings have no such guarantee.
    pending = review.get("unresolved")
    claim_ids = {claim.claim_id for claim in snapshot.claims}
    advisory_repairs = _advisory_repair_ids(review)
    return (
        isinstance(pending, list)
        and bool(pending)
        and all(_is_accounted_unresolved(item, claim_ids, advisory_repairs) for item in pending)
    )


def _family_readiness(
    projection: PolicyProjection, *, source_complete: bool
) -> list[dict[str, object]]:
    mapped = {(claim.scope.resource_id, claim.scope.action) for claim in projection.claims}
    scoped_reasons: dict[tuple[str, str], set[str]] = defaultdict(set)
    global_reasons = set() if source_complete else {"incomplete_source_review"}
    for item in projection.uncertainties:
        if item.scope is None:
            global_reasons.add(item.reason)
        else:
            scoped_reasons[(item.scope.resource_id, item.scope.action)].add(item.reason)
    return [
        {
            "resource_id": family[0],
            "action": family[1],
            "reasons": sorted(global_reasons | scoped_reasons.get(family, set())),
        }
        for family in sorted(mapped.union(scoped_reasons))
    ]
