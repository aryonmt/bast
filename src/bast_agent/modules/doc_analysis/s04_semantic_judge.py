"""Stage 4: source-grounded semantic review and bounded repair."""

from collections.abc import Callable
from typing import Literal

from bast_agent.domain.candidate_review import ReconciliationAudit
from bast_agent.domain.repair import RepairIssue, RepairResult
from bast_agent.domain.run import StageResult
from bast_agent.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceReviewAudit,
)
from bast_agent.kernel.hashing import dump_artifact_json, sha256_hex
from bast_agent.modules.doc_analysis.analysis_inputs import load_analysis_inputs
from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.modules.doc_analysis.candidate_reconciliation import CandidateReviewer
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer, confirmed_policy_revisions
from bast_agent.modules.doc_analysis.live_review_progress import ProgressProvider
from bast_agent.modules.doc_analysis.repair_coordinator import RepairCoordinator
from bast_agent.modules.doc_analysis.semantic_preliminary import run_preliminary_review
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.stage import StageContext
from bast_agent.ports.clock import Clock
from bast_agent.ports.llm_provider import LlmProvider

STAGE_NAME = "s04_semantic_judge"


def _snapshot(claims: tuple[SemanticClaim, ...]) -> SemanticSnapshot:
    ordered = tuple(sorted(claims, key=lambda item: item.claim_id))
    digest = sha256_hex(dump_artifact_json([claim.model_dump(mode="json") for claim in ordered]))
    return SemanticSnapshot(snapshot_id=f"S-{digest}", claims=ordered)


def _candidate_links(
    source: SourceReviewAudit, reconciliation: ReconciliationAudit
) -> tuple[SemanticSnapshot, tuple[CandidateDisposition, ...], dict[str, tuple[str, ...]]]:
    audits = reconciliation.assessments
    claim_ids = {claim.claim_id for claim in source.source_snapshot.claims}
    dispositions = []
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
        elif retained and assessment is not None and assessment.status == "supported":
            status = "retained"
            for claim_id in retained:
                claim_candidates.setdefault(claim_id, []).append(candidate_audit.candidate_id)
        else:
            status = "pending"
        dispositions.append(
            CandidateDisposition(
                candidate_id=candidate_audit.candidate_id,
                status=status,
                claim_ids=retained,
            )
        )
    confirmed = confirmed_policy_revisions(reconciliation.global_reviews)
    reviewable = set(source.reviewable_policy_ids)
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
        for claim in source.source_snapshot.claims
    )
    symbols = {
        item.candidate_id: tuple(
            claim_id
            for claim_id, candidate_ids in claim_candidates.items()
            if item.candidate_id in candidate_ids
        )
        for item in reconciliation.symbols
    }
    return _snapshot(claims), tuple(dispositions), symbols


def _repair_issues(reconciliation: ReconciliationAudit) -> list[RepairIssue]:
    linked = {
        audit.candidate_id: audit.assessment.claim_ids
        for audit in reconciliation.assessments
        if audit.assessment is not None
    }
    issues = []
    for review in reconciliation.global_reviews:
        if review.outcome != "reviewed":
            continue
        for index, issue in enumerate(review.issues):
            targets = tuple(
                sorted(
                    {claim_id for key in issue.candidate_ids for claim_id in linked.get(key, ())}
                )
            )
            if targets or issue.kind == "missing":
                issues.append(
                    RepairIssue(
                        issue_id=f"G-{sha256_hex(f'{index}:{issue.reason}')[:20]}",
                        target_ids=targets,
                        reason=issue.reason,
                        evidence=issue.evidence,
                    )
                )
    return issues


def _unresolved(
    source: SourceReviewAudit,
    reconciliation: ReconciliationAudit,
    snapshot: SemanticSnapshot,
    repairs: RepairResult | None,
) -> list[str]:
    result = [
        f"source_window:{window.target.block_id}:{window.target.start}:{window.outcome}"
        for window in source.windows
        if window.outcome != "reviewed"
    ]
    result.extend(
        f"source_window:{window.target.block_id}:{window.target.start}:uncertain"
        for window in source.windows
        if window.answer is not None and window.answer.disposition == "uncertain"
    )
    result.extend(
        f"candidate:{item.candidate_id}:{item.outcome}"
        for item in reconciliation.assessments
        if item.outcome not in {"assessed", "overridden"}
        or (item.assessment is not None and item.assessment.status == "uncertain")
    )
    result.extend(
        f"global_review:{item.outcome}:{','.join(item.candidate_ids)}"
        for item in reconciliation.global_reviews
        if item.outcome != "reviewed" or item.cross_group_pending or item.issues
    )
    result.extend(
        f"claim:{claim.claim_id}:{claim.semantic_status}:{claim.encoding_status}"
        for claim in snapshot.claims
        if claim.semantic_status in {"provisional", "unreviewed"}
        or (claim.semantic_status == "supported" and claim.relevance == "unknown")
        or (
            claim.semantic_status == "supported"
            and claim.relevance == "permission"
            and (claim.policy is None or claim.encoding_status != "structured")
        )
    )
    if repairs is not None:
        result.extend(f"repair:{item.issue_id}" for item in repairs.remaining_issues)
    return result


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
        candidate_reviewer = CandidateReviewer(reviewer, self.clock)
        global_reviewer = GlobalReviewer(reviewer, self.clock)
        reconciliation = run_preliminary_review(
            ctx,
            source_reviewer,
            candidate_reviewer,
            global_reviewer,
            redact=self.redact,
        )
        inputs = load_analysis_inputs(ctx)
        source = SourceReviewAudit.model_validate_json(
            ctx.store.read_bytes(ctx.run_id, "source_review.json")
        )
        snapshot, dispositions, _ = _candidate_links(source, reconciliation)
        repair_issues = _repair_issues(reconciliation)
        repairs = (
            RepairCoordinator(proposer, reviewer, self.clock).run(
                snapshot, repair_issues, inputs.blocks.blocks, cancelled=ctx.is_cancelled
            )
            if repair_issues
            else None
        )
        if repairs is not None:
            snapshot = repairs.snapshot
        unresolved = _unresolved(source, reconciliation, snapshot, repairs)
        source_calls = len({item.batch_id for item in source.windows if item.batch_id is not None})
        candidate_calls = len(
            {item.batch_id for item in reconciliation.assessments if item.batch_id is not None}
        )
        global_calls = len(
            {item.batch_id for item in reconciliation.global_reviews if item.batch_id is not None}
        )
        repair_calls = (
            proposer.counter + reviewer.counter - source_calls - candidate_calls - global_calls
        )
        call_counts = {
            "source_review": source_calls,
            "candidate_reconciliation": candidate_calls,
            "global_review": global_calls,
            "repair": repair_calls,
            "total": source_calls + candidate_calls + global_calls + repair_calls,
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
                for review in reconciliation.global_reviews
                for issue in review.issues
            ],
            "semantic_complete": semantic_complete,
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
            f"نامزدهای مرحله‌ی ۲: {len(dispositions)}؛ موارد حل‌نشده: {len(unresolved)}.\n\n"
            f"تعداد فراخوانی مدل: {call_counts['total']} (منبع {source_calls}، "
            f"تطبیق {candidate_calls}، نگاه کلان {global_calls}، ترمیم {repair_calls}).\n"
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
