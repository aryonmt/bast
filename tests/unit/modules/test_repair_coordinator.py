"""Semantic repair cycles are bounded and changes require independent review."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.repair import RepairIssue
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.repair_coordinator import RepairCoordinator
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse, LlmUnavailableError
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class Proposer:
    def __init__(self) -> None:
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        data = json.loads(request.user_prompt)
        current = data["snapshot"]["claims"][0]
        next_claim = {
            **current,
            "revision": current["revision"] + 1,
            "text": f"revision {self.calls}",
        }
        patch = {
            "action": "replace",
            "snapshot_id": data["snapshot"]["snapshot_id"],
            "target_ids": [current["claim_id"]],
            "expected_revisions": {current["claim_id"]: current["revision"]},
            "outputs": [next_claim],
            "reason": "correct claim",
            "evidence": current["evidence"],
        }
        answer = request.response_schema.model_validate({"patches": [patch], "disagreement": None})
        return LlmResponse(
            parsed=answer, raw_text="", model="proposer", model_version="v1", duration_ms=0
        )


class Reviewer:
    def __init__(self) -> None:
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        data = json.loads(request.user_prompt)
        current = data["snapshot"]["claims"][0]
        issue = {
            "issue_id": f"i{self.calls}",
            "target_ids": [current["claim_id"]],
            "reason": "needs another correction",
            "evidence": current["evidence"],
        }
        decision = {
            "snapshot_id": data["snapshot"]["snapshot_id"],
            "claim_id": current["claim_id"],
            "revision": current["revision"],
            "status": "supported",
            "evidence": current["evidence"],
            "reviewer": "ignored",
        }
        parsed = request.response_schema.model_validate(
            {"decisions": [decision], "remaining_issues": [issue]}
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
        )


def test_repair_uses_at_most_two_cycles_and_records_remaining_issue() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=4,
    )
    evidence = EvidenceSpan(
        block_id="b", start=0, end=4, evidence_hash=f"sha256:{sha256_hex('rule')}"
    )
    initial = SemanticSnapshot(
        snapshot_id="s",
        claims=(SemanticClaim(claim_id="a", revision=1, text="original", evidence=(evidence,)),),
    )
    issue = RepairIssue(issue_id="i0", target_ids=("a",), reason="correct", evidence=(evidence,))
    proposer, reviewer = Proposer(), Reviewer()
    result = RepairCoordinator(proposer, reviewer, FakeClock()).run(initial, (issue,), [block])
    assert (proposer.calls, reviewer.calls) == (2, 2)
    assert len(result.rounds) == 2
    assert result.snapshot.claims[0].revision == 3
    assert len(result.remaining_issues) == 1
    assert all(item.reviewer_model == "gemini-fake" for item in result.rounds)


def test_reviewer_failure_stops_repairs_and_keeps_staged_claim_unreviewed() -> None:
    class BrokenReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            msg = "offline"
            raise LlmUnavailableError(msg)

    block = Block(
        id="b",
        type="paragraph",
        text="rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=4,
    )
    evidence = EvidenceSpan(
        block_id="b", start=0, end=4, evidence_hash=f"sha256:{sha256_hex('rule')}"
    )
    initial = SemanticSnapshot(
        snapshot_id="s",
        claims=(SemanticClaim(claim_id="a", revision=1, text="original", evidence=(evidence,)),),
    )
    issue = RepairIssue(issue_id="i", target_ids=("a",), reason="correct", evidence=(evidence,))
    proposer = Proposer()
    result = RepairCoordinator(proposer, BrokenReviewer(), FakeClock()).run(
        initial, (issue,), [block]
    )
    assert proposer.calls == 1
    assert result.rounds[0].outcome == "reviewer_error"
    assert result.snapshot.claims[0].revision == 2
    assert result.snapshot.claims[0].semantic_status == "unreviewed"
    assert result.remaining_issues == (issue,)


def test_same_model_review_cannot_claim_independent_support() -> None:
    class SameModelReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            data = json.loads(request.user_prompt)
            item = data["snapshot"]["claims"][0]
            decision = {
                "snapshot_id": data["snapshot"]["snapshot_id"],
                "claim_id": item["claim_id"],
                "revision": item["revision"],
                "status": "supported",
                "evidence": item["evidence"],
                "reviewer": "same",
            }
            answer = request.response_schema.model_validate(
                {"decisions": [decision], "remaining_issues": []}
            )
            return LlmResponse(
                parsed=answer, raw_text="", model="proposer", model_version="v1", duration_ms=0
            )

    block = Block(
        id="b",
        type="paragraph",
        text="rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=4,
    )
    evidence = EvidenceSpan(
        block_id="b", start=0, end=4, evidence_hash=f"sha256:{sha256_hex('rule')}"
    )
    initial = SemanticSnapshot(
        snapshot_id="s",
        claims=(SemanticClaim(claim_id="a", revision=1, text="original", evidence=(evidence,)),),
    )
    issue = RepairIssue(issue_id="i", target_ids=("a",), reason="correct", evidence=(evidence,))
    result = RepairCoordinator(Proposer(), SameModelReviewer(), FakeClock()).run(
        initial, (issue,), [block]
    )
    assert result.snapshot.claims[0].semantic_status != "supported"
    assert result.remaining_issues
    assert not result.rounds[0].independent_review
    assert result.snapshot == initial
    assert result.rounds[0].outcome == "non_independent_review"
    assert result.rounds[0].proposal is not None


def test_repair_request_does_not_include_unrelated_claims() -> None:
    class ScopedProposer(Proposer):
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            data = json.loads(request.user_prompt)
            assert [item["claim_id"] for item in data["snapshot"]["claims"]] == ["a"]
            return super().generate_structured(request)

    block = Block(
        id="b",
        type="paragraph",
        text="rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=4,
    )
    evidence = EvidenceSpan(
        block_id="b", start=0, end=4, evidence_hash=f"sha256:{sha256_hex('rule')}"
    )
    initial = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(claim_id="a", revision=1, text="original", evidence=(evidence,)),
            SemanticClaim(
                claim_id="unrelated", revision=1, text="x" * 100000, evidence=(evidence,)
            ),
        ),
    )
    issue = RepairIssue(issue_id="i", target_ids=("a",), reason="correct", evidence=(evidence,))
    proposer = ScopedProposer()
    result = RepairCoordinator(proposer, Reviewer(), FakeClock()).run(initial, (issue,), [block])
    assert proposer.calls > 0
    assert any(claim.claim_id == "unrelated" for claim in result.snapshot.claims)
    assert all("unrelated" not in issue.target_ids for issue in result.remaining_issues)
