"""Build the unresolved item list for the semantic review audit."""

from src.domain.s4_candidate_review import ReconciliationAudit
from src.domain.s4_repair import RepairResult
from src.domain.semantic_model import SemanticSnapshot, SourceReviewAudit
from src.modules.doc_analysis.s4_repair_evidence import _issue_id


def unresolved_review_items(
    source: SourceReviewAudit,
    reconciliation: ReconciliationAudit,
    snapshot: SemanticSnapshot,
    repairs: RepairResult | None,
) -> list[str]:
    """Collect unresolved coverage, review, claim, and repair items."""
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
    assessed = {item.candidate_id for item in reconciliation.assessments}
    result.extend(
        f"candidate:{item.candidate_id}:not_assessed"
        for item in source.candidate_dispositions
        if item.status == "pending" and item.candidate_id not in assessed
    )
    reviewed_repair = repairs is not None and any(
        item.outcome == "reviewed" and item.independent_review for item in repairs.rounds
    )
    remaining_ids = {item.issue_id for item in repairs.remaining_issues} if repairs else set()
    result.extend(
        f"global_review:{item.outcome}:{','.join(item.candidate_ids)}"
        for item in reconciliation.global_reviews
        if item.outcome != "reviewed"
        or item.cross_group_pending
        or (
            item.issues
            and (
                not reviewed_repair
                or any(
                    _issue_id(item, index, issue) in remaining_ids
                    for index, issue in enumerate(item.issues)
                )
            )
        )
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
