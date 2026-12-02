"""Candidate links cannot promote an uncertain assessment to a retained claim."""

import pytest

from bast_agent.domain.candidate_review import (
    CandidateAssessment,
    CandidateReviewAudit,
    ReconciliationAudit,
)
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.global_review import GlobalIssue, GlobalReviewAudit
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot, SourceReviewAudit
from bast_agent.modules.doc_analysis.repair_evidence import repair_issues_from_reviews
from bast_agent.modules.doc_analysis.s04_semantic_judge import _candidate_links

pytestmark = pytest.mark.unit


def test_uncertain_candidate_link_remains_pending() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
    claim = SemanticClaim(claim_id="c", revision=1, text="rule", evidence=(span,))
    source = SourceReviewAudit(
        run_id="r",
        document_hash="h",
        intake_digest="x",
        prompt_hash="p",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="s", claims=(claim,)),
    )
    assessment = CandidateAssessment(
        candidate_id="candidate",
        status="uncertain",
        reason="missing context",
        evidence=(span,),
        claim_ids=("c",),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(
            CandidateReviewAudit(
                candidate_id="candidate", outcome="assessed", assessment=assessment
            ),
        ),
    )
    _, dispositions, _ = _candidate_links(source, reconciliation)
    assert dispositions[0].status == "pending"
    assert dispositions[0].claim_ids == ("c",)


def test_missing_claim_creates_repair_issue_without_existing_claim_id() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
    issue = GlobalIssue(
        kind="missing", candidate_ids=("candidate",), reason="Missing exception", evidence=(span,)
    )
    review = GlobalReviewAudit(candidate_ids=("candidate",), outcome="reviewed", issues=(issue,))
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(),
        global_reviews=(review,),
    )
    issues = repair_issues_from_reviews(reconciliation)
    assert len(issues) == 1
    assert issues[0].target_ids == ()
    assert issues[0].evidence == (span,)
