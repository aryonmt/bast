"""Build the unresolved item list for the semantic review audit."""

from bast_agent.domain.candidate_review import ReconciliationAudit
from bast_agent.domain.repair import RepairResult
from bast_agent.domain.semantic_model import SemanticSnapshot, SourceReviewAudit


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
