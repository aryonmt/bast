"""Stage 5: deterministic permission projection and verified stage 6 package."""

import json
from collections.abc import Callable
from typing import Any

from bast_agent.domain.policy import PolicyProjection
from bast_agent.domain.run import StageResult
from bast_agent.domain.semantic_model import SemanticSnapshot
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from bast_agent.modules.doc_analysis.analysis_package import publish_manifest
from bast_agent.modules.doc_analysis.policy_projection import compile_policy
from bast_agent.modules.stage import StageContext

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
        projection = compile_policy(
            snapshot,
            source_complete=(
                review.get("coverage_complete") is True and review.get("semantic_complete") is True
            ),
        )
        families = _family_readiness(projection)
        matrix = {
            "schema_version": "1.0",
            "run_id": ctx.run_id,
            "document_hash": inputs.intake.document_hash,
            "snapshot_id": snapshot.snapshot_id,
            "claims": [item.model_dump(mode="json") for item in projection.claims],
            "uncertainties": [item.model_dump(mode="json") for item in projection.uncertainties],
            "dispositions": [item.model_dump(mode="json") for item in projection.dispositions],
            "global_incomplete": projection.global_incomplete,
            "family_readiness": families,
        }
        matrix_ref = ctx.write_json("matrix.json", self.redact(matrix))
        complete = review.get("semantic_complete") is True and not projection.global_incomplete
        manifest = publish_manifest(
            ctx,
            document_hash=inputs.intake.document_hash,
            snapshot_id=snapshot.snapshot_id,
            complete=complete,
        )
        manifest_ref = ctx.store.write_json(
            ctx.run_id, "analysis_manifest.json", self.redact(manifest.model_dump(mode="json"))
        )
        return StageResult(
            stage=self.name,
            artifacts=(matrix_ref, manifest_ref),
            summary={
                "claims": len(projection.claims),
                "complete": complete,
                "global_incomplete": projection.global_incomplete,
            },
        )


def _family_readiness(projection: PolicyProjection) -> list[dict[str, object]]:
    scopes = {claim.scope for claim in projection.claims}
    scopes.update(item.scope for item in projection.uncertainties if item.scope is not None)
    return [
        {
            "resource_id": scope.resource_id,
            "action": scope.action,
            "mapping_ready": any(
                claim.scope.resource_id == scope.resource_id and claim.scope.action == scope.action
                for claim in projection.claims
            ),
            "definitive_ready": not projection.global_incomplete
            and not any(
                item.scope is None
                or (
                    item.scope.resource_id == scope.resource_id
                    and item.scope.action == scope.action
                )
                for item in projection.uncertainties
            ),
            "reasons": [
                item.reason
                for item in projection.uncertainties
                if item.scope is None
                or (
                    item.scope.resource_id == scope.resource_id
                    and item.scope.action == scope.action
                )
            ],
        }
        for scope in sorted(
            scopes, key=lambda item: (item.resource_id, item.action, item.field_id or "")
        )
    ]
