"""Bind repair citations to the exact source blocks supplied to the model."""

from collections.abc import Sequence

from src.domain.blocks import Block
from src.domain.document_review import EvidenceSpan
from src.domain.s4_candidate_review import ReconciliationAudit
from src.domain.s4_global_review import GlobalIssue, GlobalReviewAudit
from src.domain.s4_repair import RepairIssue
from src.domain.semantic_model import SemanticSnapshot
from src.kernel.hashing import dump_artifact_json, sha256_hex


def repair_issues_from_reviews(
    reconciliation: ReconciliationAudit, snapshot: SemanticSnapshot | None = None
) -> list[RepairIssue]:
    """Translate global issues without dropping source-only or unmapped findings.

    Args:
        reconciliation: Recorded global reviews and optional candidate assessments.
        snapshot: Active claims used to recover targets from matching source evidence.

    Returns:
        Repair requests retaining every reviewed issue, even without a known target.
    """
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
            if not targets and snapshot is not None and issue.kind != "missing":
                targets = tuple(
                    sorted(
                        claim.claim_id
                        for claim in snapshot.claims
                        if any(
                            evidence.block_id == cited.block_id
                            and evidence.evidence_hash == cited.evidence_hash
                            and evidence.start < cited.end
                            and cited.start < evidence.end
                            for evidence in claim.evidence
                            for cited in issue.evidence
                        )
                    )
                )
            issues.append(
                RepairIssue(
                    issue_id=_issue_id(review, index, issue),
                    target_ids=targets,
                    reason=issue.reason,
                    evidence=issue.evidence,
                )
            )
    return issues


def _issue_id(review: GlobalReviewAudit, index: int, issue: GlobalIssue) -> str:
    seed = dump_artifact_json(
        [review.batch_id, index, issue.kind, issue.reason, issue.candidate_ids]
    )
    return f"G-{sha256_hex(seed)[:20]}"


def review_is_independent(proposer: str | None, reviewer: str | None) -> bool:
    """Check that two model identities are present and differ."""
    first, second = (proposer or "").strip().casefold(), (reviewer or "").strip().casefold()
    return bool(first and second and first != second)


def review_scope_issues(
    before: SemanticSnapshot, staged: SemanticSnapshot, issues: Sequence[RepairIssue]
) -> tuple[RepairIssue, ...]:
    """Add newly created claims to the scope of repair review."""
    added = {claim.claim_id for claim in staged.claims} - {
        claim.claim_id for claim in before.claims
    }
    return (
        *issues,
        *(
            RepairIssue(
                issue_id=f"added:{claim.claim_id}",
                target_ids=(claim.claim_id,),
                reason="Review added claim",
                evidence=claim.evidence,
            )
            for claim in staged.claims
            if claim.claim_id in added
        ),
    )


def scoped_snapshot(snapshot: SemanticSnapshot, issues: Sequence[RepairIssue]) -> SemanticSnapshot:
    """Select issue targets, referenced claims and dependent claims for model context."""
    selected = {key for issue in issues for key in (*issue.target_ids, *issue.dependent_scope)}
    while True:
        expanded = selected | {
            claim.claim_id for claim in snapshot.claims if selected.intersection(claim.references)
        }
        expanded.update(
            ref
            for claim in snapshot.claims
            if claim.claim_id in expanded
            for ref in claim.references
        )
        if expanded == selected:
            break
        selected = expanded
    return SemanticSnapshot(
        snapshot_id=snapshot.snapshot_id,
        claims=tuple(claim for claim in snapshot.claims if claim.claim_id in selected),
    )


def build_repair_sources(
    snapshot: SemanticSnapshot, issues: Sequence[RepairIssue], blocks: Sequence[Block]
) -> tuple[list[dict[str, object]], dict[str, tuple[str, int]]]:
    """Return source excerpts and the digest/length index for all active citations."""
    index = {block.id: block for block in blocks}
    source_index = {
        block.id: (f"sha256:{sha256_hex(block.text)}", len(block.text)) for block in blocks
    }
    ids = dict.fromkeys(span.block_id for claim in snapshot.claims for span in claim.evidence)
    ids.update(dict.fromkeys(span.block_id for issue in issues for span in issue.evidence))
    sources: list[dict[str, object]] = [
        {"block_id": key, "text": index[key].text, "hash": source_index[key][0]}
        for key in ids
        if key in index
    ]
    return sources, source_index


def citations_were_sent(
    spans: Sequence[EvidenceSpan], sources: Sequence[dict[str, object]]
) -> bool:
    """Check every citation against the exact source content sent in this request."""
    by_id = {str(source["block_id"]): source for source in sources}
    return all(
        span.block_id in by_id
        and span.evidence_hash == by_id[span.block_id]["hash"]
        and 0 <= span.start < span.end <= len(str(by_id[span.block_id]["text"]))
        for span in spans
    )
