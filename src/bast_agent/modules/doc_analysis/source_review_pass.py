"""Read frozen inputs and persist an independent source-first review pass."""

from collections.abc import Callable

from bast_agent.domain.semantic_model import SourceReviewAudit
from bast_agent.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.doc_analysis.source_snapshot import build_source_snapshot
from bast_agent.modules.doc_analysis.symbol_inventory import (
    build_symbol_inventory,
    field_entities,
    symbol_legend,
)
from bast_agent.modules.stage import RunCancelled, StageContext


def run_source_review_pass(
    ctx: StageContext, reviewer: SourceReviewer, *, redact: Callable[[object], object]
) -> SourceReviewAudit:
    """Persist source coverage, claim semantics and pending candidate reconciliation."""
    inputs = load_analysis_inputs(ctx)
    symbols = build_symbol_inventory(inputs.intake, inputs.model, inputs.blocks.blocks)
    windows = reviewer.review(
        inputs.blocks.blocks,
        symbols=symbol_legend(symbols, field_entities(inputs.model)),
        cancelled=ctx.is_cancelled,
    )
    snapshot = build_source_snapshot(
        inputs.intake, windows, blocks=inputs.blocks.blocks, symbols=symbols
    )
    interrupted = bool(ctx.is_cancelled and ctx.is_cancelled())
    report = SourceReviewAudit(
        run_id=ctx.run_id,
        document_hash=inputs.intake.document_hash,
        intake_digest=inputs.intake_digest,
        prompt_hash=reviewer.prompt_hash,
        coverage_complete=not interrupted and all(item.outcome == "reviewed" for item in windows),
        interrupted=interrupted,
        windows=windows,
        candidate_dispositions=snapshot.candidate_dispositions,
        source_snapshot=snapshot.snapshot,
        reviewable_policy_ids=snapshot.reviewable_policy_ids,
        encodable_policy_ids=snapshot.encodable_policy_ids,
    )
    ctx.write_json("source_review.json", redact(report.model_dump(mode="json")))
    if interrupted:
        raise RunCancelled
    return report
