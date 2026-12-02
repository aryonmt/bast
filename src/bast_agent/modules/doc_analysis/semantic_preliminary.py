"""Run source-first discovery then provisional candidate reconciliation."""

from collections.abc import Callable

from bast_agent.domain.candidate_review import ReconciliationAudit
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from bast_agent.modules.doc_analysis.candidate_reconciliation import CandidateReviewer
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.doc_analysis.source_review_pass import run_source_review_pass
from bast_agent.modules.doc_analysis.symbol_inventory import (
    build_operation_inventory,
    build_symbol_inventory,
    related_sources,
)
from bast_agent.modules.stage import RunCancelled, StageContext


def run_preliminary_review(
    ctx: StageContext,
    source_reviewer: SourceReviewer,
    candidate_reviewer: CandidateReviewer,
    global_reviewer: GlobalReviewer,
    *,
    redact: Callable[[object], object],
) -> ReconciliationAudit:
    """Persist independent source coverage and provisional evidence-based assessments."""
    source = run_source_review_pass(ctx, source_reviewer, redact=redact)
    source_bytes = ctx.store.read_bytes(ctx.run_id, "source_review.json")
    inputs = load_analysis_inputs(ctx)
    if source.intake_digest != inputs.intake_digest:
        msg = "Intake changed between source review and reconciliation"
        raise Stage3DocumentMismatchError(msg)
    symbols = build_symbol_inventory(inputs.intake, inputs.model, inputs.blocks.blocks)
    links = related_sources(inputs.intake, inputs.model, symbols, inputs.blocks.blocks)
    assessments = candidate_reviewer.review(
        inputs.intake,
        inputs.model,
        inputs.blocks.blocks,
        snapshot=source.source_snapshot,
        cancelled=ctx.is_cancelled,
        override_bytes=inputs.override_bytes,
        related_sources=links,
    )
    reviewable = (
        set(source.reviewable_policy_ids) if not inputs.intake.override_directives else set()
    )
    global_reviews = global_reviewer.review(
        symbols,
        inputs.blocks.blocks,
        cancelled=ctx.is_cancelled,
        policy_claims=tuple(
            claim for claim in source.source_snapshot.claims if claim.claim_id in reviewable
        ),
    )
    interrupted = bool(ctx.is_cancelled and ctx.is_cancelled())
    audit = ReconciliationAudit(
        run_id=ctx.run_id,
        document_hash=inputs.intake.document_hash,
        source_review_digest=f"sha256:{sha256_hex(source_bytes)}",
        interrupted=interrupted,
        symbols=symbols,
        operations=build_operation_inventory(inputs.intake, inputs.model),
        assessments=assessments,
        global_reviews=global_reviews,
    )
    ctx.write_json("reconciliation.json", redact(audit.model_dump(mode="json")))
    if interrupted:
        raise RunCancelled
    return audit
