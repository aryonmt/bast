"""Run source-first discovery then provisional candidate reconciliation."""

from collections.abc import Callable

from src.domain.claim_review import PolicyDraftBatch
from src.domain.s4_candidate_review import CandidateReviewAudit, ReconciliationAudit
from src.kernel.errors import Stage3DocumentMismatchError
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from src.modules.doc_analysis.policy_canonical import noncanonical_reviewable_ids
from src.modules.doc_analysis.policy_projection import compile_policy, field_inventory
from src.modules.doc_analysis.s4_candidate_reconciliation import CandidateReviewer
from src.modules.doc_analysis.s4_global_review import GlobalReviewer
from src.modules.doc_analysis.s4_ownership_drafting import (
    encode_explicit_ownership,
    encode_explicit_public_fields,
)
from src.modules.doc_analysis.s4_policy_drafting import (
    apply_policy_drafts,
    encode_policy_drafts,
)
from src.modules.doc_analysis.s4_source_review import SourceReviewer
from src.modules.doc_analysis.s4_source_review_pass import run_source_review_pass
from src.modules.doc_analysis.s4_symbol_inventory import (
    build_operation_inventory,
    build_symbol_inventory,
    field_entities,
    related_sources,
)
from src.modules.stage import RunCancelled, StageContext
from src.ports.llm_provider import LlmProvider


def run_preliminary_review(
    ctx: StageContext,
    source_reviewer: SourceReviewer,
    candidate_reviewer: CandidateReviewer,
    global_reviewer: GlobalReviewer,
    *,
    redact: Callable[[object], object],
    policy_provider: LlmProvider | None = None,
) -> ReconciliationAudit:
    """Persist independent source coverage and provisional evidence-based assessments.

    Candidate reconciliation is a deliberate fallback (decisions.md section 15): it runs only
    when ``policy_provider`` is absent or no source window was reviewed.
    """
    source = run_source_review_pass(ctx, source_reviewer, redact=redact)
    source_bytes = ctx.store.read_bytes(ctx.run_id, "source_review.json")
    inputs = load_analysis_inputs(ctx)
    if source.intake_digest != inputs.intake_digest:
        msg = "Intake changed between source review and reconciliation"
        raise Stage3DocumentMismatchError(msg)
    symbols = build_symbol_inventory(inputs.intake, inputs.model, inputs.blocks.blocks)
    operations = build_operation_inventory(inputs.intake, inputs.model)
    assessments: tuple[CandidateReviewAudit, ...] = ()
    has_reviewed = any(w.outcome == "reviewed" for w in source.windows)
    if not (policy_provider is not None and has_reviewed):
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
    raw_reviewable = (
        set(source.reviewable_policy_ids) if not inputs.intake.override_directives else set()
    )
    fields = field_inventory(inputs.model.get("business_fields"))
    reencode_ids: frozenset[str] = frozenset()
    if policy_provider is not None and raw_reviewable:
        preview = compile_policy(
            source.source_snapshot,
            source_complete=True,
            source_blocks=inputs.blocks.blocks,
            field_inventory=fields,
        )
        flagged = {
            gap.claim_id
            for gap in preview.uncertainties
            if gap.claim_id is not None and gap.reason != "unresolved_semantic_claim"
        }
        reencode_ids = (noncanonical_reviewable_ids(source, symbols) | flagged) & raw_reviewable
    reviewable = raw_reviewable - reencode_ids
    literal = (
        encode_explicit_ownership(
            source.source_snapshot.claims,
            (*source.encodable_policy_ids, *sorted(reencode_ids)),
            inputs.blocks.blocks,
            symbols,
        )
        if not inputs.intake.override_directives
        else ()
    )
    public = (
        encode_explicit_public_fields(
            source.source_snapshot.claims,
            (*source.encodable_policy_ids, *sorted(reencode_ids)),
            inputs.blocks.blocks,
            symbols,
            fields=fields,
        )
        if not inputs.intake.override_directives
        else ()
    )
    literal_ids = frozenset(item.claim_id for item in (*literal, *public))
    encoding = (
        encode_policy_drafts(
            source,
            inputs.blocks.blocks,
            policy_provider,
            cancelled=ctx.is_cancelled,
            exclude=literal_ids,
            extra_ids=reencode_ids,
            vocabulary=(symbols, operations),
            field_entities=field_entities(inputs.model),
        )
        if policy_provider is not None and not inputs.intake.override_directives
        else ()
    )
    local_batches = (
        PolicyDraftBatch(
            claim_ids=tuple(item.claim_id for item in literal),
            proposals=literal,
            outcome="answered",
            method="explicit_ownership",
        ),
        PolicyDraftBatch(
            claim_ids=tuple(item.claim_id for item in public),
            proposals=public,
            outcome="answered",
            method="explicit_public_fields",
        ),
    )
    encoding = (*(batch for batch in local_batches if batch.proposals), *encoding)
    reviewable.update(item.claim_id for batch in encoding for item in batch.proposals)
    applied = apply_policy_drafts(source, encoding, reencode_ids=reencode_ids, symbols=symbols)
    global_reviews = global_reviewer.review(
        symbols,
        inputs.blocks.blocks,
        cancelled=ctx.is_cancelled,
        policy_claims=tuple(claim for claim in applied if claim.claim_id in reviewable),
    )
    interrupted = bool(ctx.is_cancelled and ctx.is_cancelled())
    audit = ReconciliationAudit(
        run_id=ctx.run_id,
        document_hash=inputs.intake.document_hash,
        source_review_digest=f"sha256:{sha256_hex(source_bytes)}",
        symbols=symbols,
        operations=operations,
        assessments=assessments,
        global_reviews=global_reviews,
        policy_encoding=encoding,
    )
    ctx.write_json("reconciliation.json", redact(audit.model_dump(mode="json")))
    if interrupted:
        raise RunCancelled
    return audit
