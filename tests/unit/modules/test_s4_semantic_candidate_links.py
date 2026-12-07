"""Candidate links cannot promote an uncertain assessment to a retained claim."""

import pytest

from src.domain.document_review import EvidenceSpan
from src.domain.s4_candidate_review import (
    CandidateAssessment,
    CandidateReviewAudit,
    ReconciliationAudit,
)
from src.domain.s4_global_review import GlobalIssue, GlobalReviewAudit
from src.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceReviewAudit,
)
from src.modules.doc_analysis.s4_repair_evidence import repair_issues_from_reviews
from src.modules.doc_analysis.s4_semantic_judge import (
    _candidate_links,
    _reconcile_omitted_context,
)

pytestmark = pytest.mark.unit


def test_source_candidates_are_preserved_when_fallback_reconciliation_is_skipped() -> None:
    source = SourceReviewAudit(
        run_id="r",
        document_hash="h",
        intake_digest="i",
        prompt_hash="p",
        coverage_complete=True,
        windows=(),
        source_snapshot=SemanticSnapshot(snapshot_id="s"),
        candidate_dispositions=(CandidateDisposition(candidate_id="candidate"),),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(),
    )
    _, dispositions = _candidate_links(source, reconciliation)
    assert dispositions == source.candidate_dispositions
    assert any(item.status == "pending" for item in dispositions)


def test_unmapped_global_conflict_is_not_silently_discarded() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
    issue = GlobalIssue(
        kind="conflict",
        candidate_ids=("role",),
        reason="conflicting rules",
        evidence=(span,),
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
    issues = repair_issues_from_reviews(reconciliation)
    assert len(issues) == 1
    assert issues[0].reason == issue.reason


def test_source_only_repair_targets_only_claims_with_matching_evidence() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=2, evidence_hash="h")
    other = span.model_copy(update={"evidence_hash": "different"})
    issue = GlobalIssue(
        kind="conflict",
        candidate_ids=("role",),
        reason="conflicting rules",
        evidence=(span,),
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
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(claim_id="relevant", revision=1, text="rule", evidence=(span,)),
            SemanticClaim(claim_id="unrelated", revision=1, text="other", evidence=(other,)),
        ),
    )
    issues = repair_issues_from_reviews(reconciliation, snapshot)
    assert issues[0].target_ids == ("relevant",)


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
    _, dispositions = _candidate_links(source, reconciliation)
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


def test_reconcile_omitted_context_restores_supported_after_clean_global_review() -> None:
    span = EvidenceSpan(block_id="b0", start=0, end=1, evidence_hash="h0")
    omitted_span = EvidenceSpan(block_id="b5", start=0, end=1, evidence_hash="h5")
    assessment = CandidateAssessment(
        candidate_id="candidate",
        status="uncertain",
        reason="matched in source",
        evidence=(span,),
        claim_ids=("c1",),
    )
    audit = CandidateReviewAudit(
        candidate_id="candidate",
        outcome="assessed",
        omitted_context=("b5",),
        downgraded_by_omitted_context=True,
        assessment=assessment,
    )
    review = GlobalReviewAudit(
        candidate_ids=("candidate",),
        outcome="reviewed",
        source_spans=(span, omitted_span),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(audit,),
        global_reviews=(review,),
    )
    reconciled = _reconcile_omitted_context(reconciliation)
    assert reconciled.assessments[0].assessment is not None
    assert reconciled.assessments[0].assessment.status == "supported"
    assert reconciled.assessments[0].omitted_context == ("b5",)


def test_reconcile_omitted_context_keeps_genuine_llm_uncertain() -> None:
    span = EvidenceSpan(block_id="b0", start=0, end=1, evidence_hash="h0")
    omitted_span = EvidenceSpan(block_id="b5", start=0, end=1, evidence_hash="h5")
    assessment = CandidateAssessment(
        candidate_id="candidate",
        status="uncertain",
        reason="genuinely ambiguous",
        evidence=(span,),
        claim_ids=("c1",),
    )
    audit = CandidateReviewAudit(
        candidate_id="candidate",
        outcome="assessed",
        omitted_context=("b5",),
        downgraded_by_omitted_context=False,
        assessment=assessment,
    )
    review = GlobalReviewAudit(
        candidate_ids=("candidate",),
        outcome="reviewed",
        source_spans=(span, omitted_span),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(audit,),
        global_reviews=(review,),
    )
    reconciled = _reconcile_omitted_context(reconciliation)
    assert reconciled.assessments[0].assessment is not None
    assert reconciled.assessments[0].assessment.status == "uncertain"


def test_reconcile_omitted_context_keeps_uncertain_when_policy_unconfirmed() -> None:
    span = EvidenceSpan(block_id="b0", start=0, end=1, evidence_hash="h0")
    omitted_span = EvidenceSpan(block_id="b5", start=0, end=1, evidence_hash="h5")
    assessment = CandidateAssessment(
        candidate_id="candidate",
        status="uncertain",
        reason="matched in source",
        evidence=(span,),
        claim_ids=("c1",),
    )
    audit = CandidateReviewAudit(
        candidate_id="candidate",
        outcome="assessed",
        omitted_context=("b5",),
        downgraded_by_omitted_context=True,
        assessment=assessment,
    )
    review = GlobalReviewAudit(
        candidate_ids=("candidate",),
        outcome="reviewed",
        source_spans=(span, omitted_span),
        policy_confirmation_ids=("c1",),
        policy_confirmations=(),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(audit,),
        global_reviews=(review,),
    )
    reconciled = _reconcile_omitted_context(reconciliation)
    assert reconciled.assessments[0].assessment is not None
    assert reconciled.assessments[0].assessment.status == "uncertain"


def test_supported_candidate_without_claim_ids_is_retained() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
    source = SourceReviewAudit(
        run_id="r",
        document_hash="h",
        intake_digest="x",
        prompt_hash="p",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="s", claims=()),
    )
    assessment = CandidateAssessment(
        candidate_id="entity_candidate",
        status="supported",
        reason="entity grounded in source",
        evidence=(span,),
        claim_ids=(),
    )
    reconciliation = ReconciliationAudit(
        run_id="r",
        document_hash="h",
        source_review_digest="x",
        symbols=(),
        assessments=(
            CandidateReviewAudit(
                candidate_id="entity_candidate", outcome="assessed", assessment=assessment
            ),
        ),
    )
    _, dispositions = _candidate_links(source, reconciliation)
    assert dispositions[0].status == "retained"
    assert dispositions[0].claim_ids == ()
