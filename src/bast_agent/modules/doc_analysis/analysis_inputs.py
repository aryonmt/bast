"""Load immutable stage 3 input with byte and ledger integrity checks."""

import json
from dataclasses import dataclass
from typing import Any

from bast_agent.domain.analysis_intake import AnalysisIntake
from bast_agent.domain.blocks import DocumentBlocks
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.stage import StageContext


@dataclass(frozen=True, slots=True)
class AnalysisInputs:
    """Validated source blocks, original candidates and stage 3 ledger."""

    intake: AnalysisIntake
    intake_digest: str
    blocks: DocumentBlocks
    model: dict[str, Any]
    override_bytes: bytes | None


def load_analysis_inputs(ctx: StageContext) -> AnalysisInputs:
    """Reject mixed, modified or incomplete intake packages before source review."""
    intake_bytes = ctx.store.read_bytes(ctx.run_id, "analysis_intake.json")
    intake = AnalysisIntake.model_validate_json(intake_bytes)
    if intake.schema_version != "1.0" or intake.run_id != ctx.run_id:
        msg = "Intake identity or version mismatch"
        raise Stage3DocumentMismatchError(msg)
    blocks_bytes = ctx.store.read_bytes(ctx.run_id, "blocks.json")
    model_bytes = ctx.store.read_bytes(ctx.run_id, "model.json")
    digests = {
        "blocks.json": f"sha256:{sha256_hex(blocks_bytes)}",
        "model.json": f"sha256:{sha256_hex(model_bytes)}",
    }
    if intake.inputs != digests:
        msg = "Frozen input digest mismatch"
        raise Stage3DocumentMismatchError(msg)
    override_bytes = None
    if intake.override_digest is not None:
        override_bytes = ctx.store.read_bytes(ctx.run_id, "rules_override.json")
        if intake.override_digest != f"sha256:{sha256_hex(override_bytes)}":
            msg = "Frozen override digest mismatch"
            raise Stage3DocumentMismatchError(msg)
    blocks = DocumentBlocks.model_validate_json(blocks_bytes)
    model = json.loads(model_bytes)
    reconstructed = build_intake(
        ctx.run_id, blocks_bytes.decode("utf-8"), model_bytes.decode("utf-8")
    )
    if (
        intake.document_hash != reconstructed.document_hash
        or intake.blocks != reconstructed.blocks
        or intake.candidates != reconstructed.candidates
    ):
        msg = "Intake ledger mismatch"
        raise Stage3DocumentMismatchError(msg)
    return AnalysisInputs(
        intake=intake,
        intake_digest=f"sha256:{sha256_hex(intake_bytes)}",
        blocks=blocks,
        model=model,
        override_bytes=override_bytes,
    )
