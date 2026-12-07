"""Repair issue identifiers stay unique across review batches."""

import pytest

from src.domain.document_review import EvidenceSpan
from src.domain.s4_candidate_review import ReconciliationAudit
from src.domain.s4_global_review import GlobalIssue, GlobalReviewAudit
from src.modules.doc_analysis.s4_repair_evidence import repair_issues_from_reviews

pytestmark = pytest.mark.unit

SPAN = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")


def _review(batch_id: int, candidate: str) -> GlobalReviewAudit:
    return GlobalReviewAudit(
        candidate_ids=(candidate,),
        batch_id=batch_id,
        outcome="reviewed",
        issues=(
            GlobalIssue(
                kind="missing", candidate_ids=(candidate,), reason="same reason", evidence=(SPAN,)
            ),
        ),
    )


def test_same_reason_in_different_batches_gets_different_issue_ids() -> None:
    audit = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="d",
        symbols=(),
        assessments=(),
        global_reviews=(_review(1, "a"), _review(2, "b")),
    )

    issues = repair_issues_from_reviews(audit)

    assert len(issues) == 2
    assert len({issue.issue_id for issue in issues}) == 2
