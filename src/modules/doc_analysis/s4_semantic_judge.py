"""Stage 4: source-grounded semantic review and bounded repair."""

from collections.abc import Callable
from typing import Literal

from src.domain.run import StageResult
from src.domain.s4_candidate_review import ReconciliationAudit
from src.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceReviewAudit,
)
from src.kernel.hashing import dump_artifact_json, sha256_hex
from src.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from src.modules.doc_analysis.call_progress import CallProgress
from src.modules.doc_analysis.policy_canonical import noncanonical_reviewable_ids
from src.modules.doc_analysis.s4_candidate_reconciliation import CandidateReviewer
from src.modules.doc_analysis.s4_global_review import (
    GlobalReviewer,
    confirmed_policy_revisions,
    global_issues,
)
from src.modules.doc_analysis.s4_live_review_progress import ProgressProvider
from src.modules.doc_analysis.s4_policy_drafting import apply_policy_drafts
from src.modules.doc_analysis.s4_repair_coordinator import RepairCoordinator
from src.modules.doc_analysis.s4_repair_evidence import repair_issues_from_reviews
from src.modules.doc_analysis.s4_semantic_preliminary import run_preliminary_review
from src.modules.doc_analysis.s4_semantic_report import render_unresolved_section
from src.modules.doc_analysis.s4_semantic_unresolved import unresolved_review_items
from src.modules.doc_analysis.s4_source_review import SourceReviewer
from src.modules.stage import StageContext
from src.ports.clock import Clock
from src.ports.llm_provider import LlmProvider

STAGE_NAME = "s04_semantic_judge"


def _snapshot(claims: tuple[SemanticClaim, ...]) -> SemanticSnapshot:
    ordered = tuple(sorted(claims, key=lambda item: item.claim_id))
    digest = sha256_hex(dump_artifact_json([claim.model_dump(mode="json") for claim in ordered]))
    return SemanticSnapshot(snapshot_id=f"S-{digest}", claims=ordered)


def _reconcile_omitted_context(reconciliation: ReconciliationAudit) -> ReconciliationAudit:
    """Restore omitted-context downgrades once complete global review verifies those blocks."""
    reviews = reconciliation.global_reviews
    if not reviews or any(
        review.outcome != "reviewed" or review.cross_group_pending for review in reviews
    ):
        return reconciliation
    covered_blocks = {span.block_id for review in reviews for span in review.source_spans}
    flagged_candidates = {
        candidate_id
        for review in reviews
        for issue in review.issues
        for candidate_id in issue.candidate_ids
    }
    flagged_blocks = {
        span.block_id for review in reviews for issue in review.issues for span in issue.evidence
    }
    confirmed_policy_ids = {claim_id for claim_id, _revision in confirmed_policy_revisions(reviews)}
    unconfirmed_policy_ids = {
        claim_id for review in reviews for claim_id in review.policy_confirmation_ids
    } - confirmed_policy_ids
    updated = []
    changed = False
    for audit in reconciliation.assessments:
        assessment = audit.assessment
        if (
            audit.downgraded_by_omitted_context
            and assessment is not None
            and assessment.status == "uncertain"
            and audit.candidate_id not in flagged_candidates
            and set(audit.omitted_context).issubset(covered_blocks)
            and not set(audit.omitted_context).intersection(flagged_blocks)
            and not {span.block_id for span in assessment.evidence}.intersection(flagged_blocks)
            and not set(assessment.claim_ids).intersection(unconfirmed_policy_ids)
        ):
            updated.append(
                audit.model_copy(
                    update={"assessment": assessment.model_copy(update={"status": "supported"})}
                )
            )
            changed = True
        else:
            updated.append(audit)
    if not changed:
        return reconciliation
    return reconciliation.model_copy(update={"assessments": tuple(updated)})


def _candidate_links(
    source: SourceReviewAudit, reconciliation: ReconciliationAudit
) -> tuple[SemanticSnapshot, tuple[CandidateDisposition, ...]]:
    audits = reconciliation.assessments
    claim_ids = {claim.claim_id for claim in source.source_snapshot.claims}
    dispositions = {item.candidate_id: item for item in source.candidate_dispositions}
    claim_candidates: dict[str, list[str]] = {}
    for candidate_audit in audits:
        assessment = candidate_audit.assessment
        retained = tuple(
            claim_id
            for claim_id in (assessment.claim_ids if assessment else ())
            if claim_id in claim_ids
        )
        if candidate_audit.outcome == "overridden" or (
            assessment is not None and assessment.status == "unsupported"
        ):
            status: Literal["pending", "retained", "unsupported", "overridden"] = (
                "overridden" if candidate_audit.outcome == "overridden" else "unsupported"
            )
        elif (
            candidate_audit.outcome == "assessed"
            and assessment is not None
            and assessment.status == "supported"
        ):
            status = "retained"
            for claim_id in retained:
                claim_candidates.setdefault(claim_id, []).append(candidate_audit.candidate_id)
        else:
            status = "pending"
        dispositions[candidate_audit.candidate_id] = CandidateDisposition(
            candidate_id=candidate_audit.candidate_id,
            status=status,
            claim_ids=retained,
        )
    confirmed = confirmed_policy_revisions(
        reconciliation.global_reviews,
        literal_drafts=tuple(
            proposal
            for batch in reconciliation.policy_encoding
            if batch.method in {"explicit_ownership", "explicit_public_fields"}
            for proposal in batch.proposals
        ),
    )
    source_reviewable = set(source.reviewable_policy_ids)
    attempted = {
        key
        for batch in reconciliation.policy_encoding
        if batch.outcome != "not_sent"
        for key in batch.claim_ids
    }
    reencode_ids = noncanonical_reviewable_ids(source, reconciliation.symbols) | (
        source_reviewable & attempted
    )
    reviewable = source_reviewable - reencode_ids
    reviewable.update(
        item.claim_id for batch in reconciliation.policy_encoding for item in batch.proposals
    )
    applied = apply_policy_drafts(
        source,
        reconciliation.policy_encoding,
        reencode_ids=reencode_ids,
        symbols=reconciliation.symbols,
    )
    claims = tuple(
        claim.model_copy(
            update={
                "candidate_ids": tuple(sorted(claim_candidates.get(claim.claim_id, ()))),
                "semantic_status": (
                    "supported"
                    if claim.claim_id in reviewable
                    and (claim.claim_id, claim.revision) in confirmed
                    else claim.semantic_status
                ),
            }
        )
        for claim in applied
    )
    return _snapshot(claims), tuple(dispositions.values())


class SemanticJudgeStage:
    """Review the original document first, reconcile candidates and preserve uncertainty."""

    name = STAGE_NAME

    def __init__(
        self,
        proposer: LlmProvider,
        reviewer: LlmProvider,
        clock: Clock,
        redact: Callable[[object], object],
    ) -> None:
        """Inject Model A, the Gemini reviewer, clock and artifact redactor."""
        self.proposer, self.reviewer, self.clock, self.redact = proposer, reviewer, clock, redact

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Write a provisional semantic snapshot and a complete review audit."""
        progress = CallProgress(
            ctx.store, ctx.run_id, lambda text: str(self.redact(text)), preserve_existing=True
        )
        reviewer = ProgressProvider(self.reviewer, progress)
        proposer = ProgressProvider(self.proposer, progress)
        source_reviewer = SourceReviewer(reviewer, self.clock)
        candidate_reviewer = CandidateReviewer(
            reviewer, self.clock, batch_size=48, max_calls=75, max_seconds=1200.0
        )
        global_reviewer = GlobalReviewer(reviewer, self.clock, max_calls=60, max_seconds=1800.0)
        ctx.log(
            STAGE_NAME,
            "شروع بازبینی منبع (Source Review)، کدگذاری قوانین و بازبینی یکپارچه...",
            level="running",
        )
        reconciliation = run_preliminary_review(
            ctx,
            source_reviewer,
            candidate_reviewer,
            global_reviewer,
            redact=self.redact,
            policy_provider=reviewer,
        )
        inputs = load_analysis_inputs(ctx)
        source = SourceReviewAudit.model_validate_json(
            ctx.store.read_bytes(ctx.run_id, "source_review.json")
        )
        reconciliation = _reconcile_omitted_context(reconciliation)
        snapshot, dispositions = _candidate_links(source, reconciliation)
        repair_issues = repair_issues_from_reviews(reconciliation, snapshot)
        ctx.log(
            STAGE_NAME,
            (
                f"بازبینی اولیه تمام شد: {len(snapshot.claims)} ادعا و "
                f"{len(repair_issues)} مورد نیازمند تعمیر."
            ),
            level="info" if not repair_issues else "warn",
            details={"claims": len(snapshot.claims), "repair_issues": len(repair_issues)},
        )
        repairs = (
            RepairCoordinator(proposer, reviewer, self.clock).run(
                snapshot, repair_issues, inputs.blocks.blocks, cancelled=ctx.is_cancelled
            )
            if repair_issues
            else None
        )
        if repairs is not None:
            snapshot = repairs.snapshot
        unresolved = unresolved_review_items(source, reconciliation, snapshot, repairs)
        source_calls = reviewer.calls_for("review_business_document_source")
        candidate_calls = reviewer.calls_for("reconcile_candidates")
        global_calls = reviewer.calls_for("review_global_inventory")
        draft_calls = reviewer.calls_for("encode_document_policies")
        initial_calls = source_calls + candidate_calls + global_calls + draft_calls
        repair_calls = proposer.counter + reviewer.counter - initial_calls
        call_counts = {
            "source_review": source_calls,
            "candidate_reconciliation": candidate_calls,
            "global_review": global_calls,
            "policy_encoding": draft_calls,
            "repair": repair_calls,
            "total": initial_calls + repair_calls,
        }
        semantic_complete = (
            source.coverage_complete
            and not unresolved
            and all(item.status != "pending" for item in dispositions)
        )
        model_artifact = {
            "schema_version": "1.1",
            "run_id": ctx.run_id,
            "document_hash": inputs.intake.document_hash,
            "snapshot_id": snapshot.snapshot_id,
            "snapshot": snapshot.model_dump(mode="json"),
            "symbols": [item.model_dump(mode="json") for item in reconciliation.symbols],
            "operations": [item.model_dump(mode="json") for item in reconciliation.operations],
            "candidate_dispositions": [item.model_dump(mode="json") for item in dispositions],
            "global_issues": [
                issue.model_dump(mode="json")
                for issue in global_issues(reconciliation.global_reviews)
            ],
        }
        review_artifact = {
            "schema_version": "1.1",
            "run_id": ctx.run_id,
            "document_hash": inputs.intake.document_hash,
            "snapshot_id": snapshot.snapshot_id,
            "semantic_complete": semantic_complete,
            "coverage_complete": source.coverage_complete,
            "source_review_digest": reconciliation.source_review_digest,
            "candidate_assessments": [
                item.model_dump(mode="json") for item in reconciliation.assessments
            ],
            "global_reviews": [
                item.model_dump(mode="json") for item in reconciliation.global_reviews
            ],
            "policy_encoding": [
                item.model_dump(mode="json") for item in reconciliation.policy_encoding
            ],
            "call_counts": call_counts,
            "repair_rounds": [item.model_dump(mode="json") for item in repairs.rounds]
            if repairs
            else [],
            "remaining_issues": [item.model_dump(mode="json") for item in repairs.remaining_issues]
            if repairs
            else [],
            "unresolved": unresolved,
        }
        model_ref = ctx.write_json("semantic_model.json", self.redact(model_artifact))
        review_ref = ctx.write_json("semantic_review.json", self.redact(review_artifact))
        report = (
            "# گزارش داوری معنایی\n\n"
            f"وضعیت تکمیل معنایی: {'کامل' if semantic_complete else 'ناقص'}\n\n"
            f"پوشش منبع: {sum(item.outcome == 'reviewed' for item in source.windows)}"
            f" از {len(source.windows)} پنجره بررسی شد.\n\n"
            f"تعداد فراخوانی مدل: {call_counts['total']} (منبع {source_calls}، "
            f"تطبیق {candidate_calls}، ساخت پیش‌نویس {draft_calls}، "
            f"نگاه کلان {global_calls}، ترمیم {repair_calls}).\n"
            f"{render_unresolved_section(unresolved, snapshot.claims)}"
        )
        report_ref = ctx.write_text("semantic_report.md", str(self.redact(report)))
        return StageResult(
            stage=self.name,
            artifacts=(model_ref, review_ref, report_ref),
            summary={
                "claims": len(snapshot.claims),
                "complete": semantic_complete,
                "unresolved": len(unresolved),
                "llm_calls": call_counts["total"],
            },
        )
