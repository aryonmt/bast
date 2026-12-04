"""Stage 5: deterministic permission projection and verified stage 6 package."""

import json
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from bast_agent.domain.business_model import BusinessField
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
        source_complete = (
            review.get("coverage_complete") is True and review.get("semantic_complete") is True
        )
        projection = compile_policy(
            snapshot,
            source_complete=source_complete,
            source_blocks=inputs.blocks.blocks,
            field_inventory=_field_inventory(inputs.model.get("business_fields")),
        )
        families = _family_readiness(projection, source_complete=source_complete)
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
        complete = not projection.global_incomplete and not projection.uncertainties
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
                "global_incomplete": projection.global_incomplete,
            },
        )


def _field_inventory(raw: object) -> dict[str, BusinessField]:
    fields: dict[str, BusinessField] = {}
    duplicates: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            try:
                field = BusinessField.model_validate(item)
            except ValidationError:
                continue
            if field.local_id in fields:
                duplicates.add(field.local_id)
            fields[field.local_id] = field
    return {key: value for key, value in fields.items() if key not in duplicates}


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
            "mapping_ready": family in mapped,
            "definitive_ready": not projection.global_incomplete
            and not global_reasons
            and family not in scoped_reasons,
            "reasons": sorted(global_reasons | scoped_reasons.get(family, set())),
        }
        for family in sorted(mapped.union(scoped_reasons))
    ]
