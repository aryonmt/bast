"""Projection preserves every claim and prevents premature definitive decisions."""

import pytest

from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.policy import (
    PolicyClaim,
    PolicyProjection,
    PolicyQuery,
    PolicyScope,
    PolicyUncertainty,
)
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.modules.doc_analysis.policy_evaluation import PermissionPolicy
from bast_agent.modules.doc_analysis.policy_projection import compile_policy
from bast_agent.modules.doc_analysis.s05_matrix import _family_readiness
from tests.unit.modules.test_permission_policy import SOURCE

pytestmark = pytest.mark.unit

SPAN = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
SCOPE = PolicyScope(resource_id="order", action="read")


def test_projection_classifies_every_claim_and_marks_unfinished_source_global() -> None:
    permission = PolicyClaim(
        claim_id="a", revision=1, scope=SCOPE, effect="allow", evidence=(SPAN,)
    )
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="allow",
                evidence=(SPAN,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=permission,
            ),
            SemanticClaim(
                claim_id="b",
                revision=1,
                text="maybe",
                evidence=(SPAN,),
                semantic_status="provisional",
                relevance="unknown",
            ),
            SemanticClaim(
                claim_id="c",
                revision=1,
                text="definition",
                evidence=(SPAN,),
                semantic_status="supported",
                relevance="other",
            ),
        ),
    )
    result = compile_policy(snapshot, source_complete=False)
    assert [(row.claim_id, row.disposition) for row in result.dispositions] == [
        ("a", "compiled"),
        ("b", "unresolved"),
        ("c", "not_applicable"),
    ]
    assert result.claims == (permission,)
    assert result.global_incomplete
    assert result.uncertainties[0].scope is None
    assert result.uncertainties[0].claim_id == "b"
    assert result.uncertainties[0].revision == 1


def test_mismatched_policy_claim_identity_is_not_compiled() -> None:
    policy = PolicyClaim(
        claim_id="other", revision=1, scope=SCOPE, effect="allow", evidence=(SPAN,)
    )
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="x",
                evidence=(SPAN,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    result = compile_policy(snapshot, source_complete=True)
    assert not result.claims
    assert result.dispositions[0].disposition == "unresolved"


def test_evaluator_from_projection_respects_global_incompleteness() -> None:
    snapshot = SemanticSnapshot(snapshot_id="s", claims=())
    projection = compile_policy(snapshot, source_complete=False)
    decision = PermissionPolicy.from_projection(projection, source=SOURCE).decide(
        PolicyQuery(scope=SCOPE)
    )
    assert decision.value == "unknown"
    assert decision.reason == "incomplete_source_review"


@pytest.mark.parametrize("source_complete", [True, False])
def test_family_readiness_has_one_row_for_multiple_field_scopes(source_complete: bool) -> None:
    email = PolicyScope(resource_id="order", action="read", field_id="email")
    amount = PolicyScope(resource_id="order", action="read", field_id="amount")
    projection = PolicyProjection(
        snapshot_id="s",
        claims=(
            PolicyClaim(claim_id="q1", revision=1, scope=email, effect="allow", evidence=(SPAN,)),
        ),
        uncertainties=(
            PolicyUncertainty(scope=amount, reason="conflicting_text", evidence=(SPAN,)),
        ),
        dispositions=(),
        global_incomplete=not source_complete,
    )

    expected_reasons = ["conflicting_text"]
    if not source_complete:
        expected_reasons.append("incomplete_source_review")
    assert _family_readiness(projection, source_complete=source_complete) == [
        {
            "resource_id": "order",
            "action": "read",
            "mapping_ready": True,
            "definitive_ready": False,
            "reasons": expected_reasons,
        }
    ]
