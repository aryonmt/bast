"""Semantic completion preserves pending work and recognizes independently closed repairs."""

import pytest

from src.domain.document_review import EvidenceSpan
from src.domain.s4_candidate_review import ReconciliationAudit
from src.domain.s4_global_review import GlobalIssue, GlobalReviewAudit
from src.domain.s4_repair import RepairResult, RepairRound
from src.domain.semantic_model import CandidateDisposition, SemanticSnapshot, SourceReviewAudit
from src.modules.doc_analysis.s4_semantic_unresolved import unresolved_review_items

pytestmark = pytest.mark.unit


def _source() -> SourceReviewAudit:
    return SourceReviewAudit(
        run_id="r",
        document_hash="h",
        intake_digest="i",
        prompt_hash="p",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="s"),
    )


def test_unassessed_source_candidate_is_present_in_unresolved_audit() -> None:
    source = _source().model_copy(
        update={
            "candidate_dispositions": (CandidateDisposition(candidate_id="candidate"),),
        }
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(),
    )
    assert unresolved_review_items(source, reconciliation, source.source_snapshot, None) == [
        "candidate:candidate:not_assessed",
    ]


@pytest.mark.parametrize("independent", [True, False])
def test_global_issue_only_closes_after_independent_repair_review(independent: bool) -> None:
    source = _source()
    snapshot = source.source_snapshot
    issue = GlobalIssue(
        kind="conflict",
        candidate_ids=("role",),
        reason="conflict",
        evidence=(EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h"),),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(),
        global_reviews=(
            GlobalReviewAudit(candidate_ids=("role",), outcome="reviewed", issues=(issue,)),
        ),
    )
    repairs = RepairResult(
        snapshot=snapshot,
        remaining_issues=(),
        rounds=(
            RepairRound(
                before=snapshot,
                after=snapshot,
                issues=(),
                independent_review=independent,
                outcome="reviewed" if independent else "non_independent_review",
            ),
        ),
    )
    remaining = unresolved_review_items(source, reconciliation, snapshot, repairs)
    assert bool(remaining) is not independent
