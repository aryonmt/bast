"""Independent source discoveries and stage 2 candidates remain traceable."""

import pytest

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeCandidate
from bast_agent.domain.document_review import EvidenceSpan, SourceClaim, WindowAnswer, WindowAudit
from bast_agent.modules.doc_analysis.source_snapshot import build_source_snapshot

pytestmark = pytest.mark.unit


def test_source_first_keeps_multiple_claims_and_all_candidates_pending() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=3, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="first",
                    kind="rule",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="permission",
                    encoding_status="structured",
                    policy_draft={
                        "scope": {"resource_id": "invoice", "action": "approve"},
                        "effect": "allow",
                    },
                ),
                SourceClaim(
                    text="second",
                    kind="exception",
                    evidence=(span,),
                    semantic_status="provisional",
                    relevance="permission",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(
        run_id="r",
        document_hash="d",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(candidate_id="c1", kind="cards", position=0),
            IntakeCandidate(candidate_id="c2", kind="cards", position=1, quarantined=True),
        ),
    )
    first = build_source_snapshot(intake, (audit,))
    second = build_source_snapshot(intake, (audit,))
    assert first == second
    assert [claim.text for claim in first.snapshot.claims] == ["first", "second"]
    assert [claim.semantic_status for claim in first.snapshot.claims] == [
        "provisional",
        "provisional",
    ]
    assert first.snapshot.claims[0].policy is not None
    assert first.snapshot.claims[0].policy.scope.resource_id == "invoice"
    assert [item.candidate_id for item in first.candidate_dispositions] == ["c1", "c2"]
    assert all(item.status == "pending" for item in first.candidate_dispositions)


def test_invalid_permission_draft_cannot_be_published_as_supported() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=3, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="A role may act.",
                    kind="rule",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="permission",
                    encoding_status="structured",
                    policy_draft={"scope": {"resource_id": "invoice"}},
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    claim = build_source_snapshot(intake, (audit,)).snapshot.claims[0]
    assert claim.semantic_status == "provisional"
    assert claim.encoding_status == "unresolved"
    assert claim.policy is None
