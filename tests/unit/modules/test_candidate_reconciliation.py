"""Candidate reviews preserve omissions and reject fabricated evidence."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeCandidate, OverrideDirective
from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.policy import PolicyClaim
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.candidate_reconciliation import CandidateReviewer
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class PartialReviewer:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        source = payload["sources"][0]["span"]
        source["end"] += 100
        parsed = request.response_schema.model_validate(
            {
                "assessments": [
                    {
                        "candidate_id": payload["candidates"][0]["candidate_id"],
                        "status": "supported",
                        "reason": "claimed support",
                        "evidence": [source],
                        "claim_ids": [],
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
        )


class ValidReviewer:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        parsed = request.response_schema.model_validate(
            {
                "assessments": [
                    {
                        "candidate_id": item["candidate_id"],
                        "status": "supported",
                        "reason": "source",
                        "evidence": [payload["sources"][0]["span"]],
                        "claim_ids": [],
                    }
                    for item in payload["candidates"]
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=1
        )


def test_invalid_and_omitted_assessments_remain_pending() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="business rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=13,
    )
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(candidate_id="c1", kind="cards", position=0, source_blocks=("b",)),
            IntakeCandidate(candidate_id="c2", kind="cards", position=1, source_blocks=("b",)),
        ),
    )
    model = {"cards": [{"local_id": "one"}, {"local_id": "two"}]}
    result = CandidateReviewer(PartialReviewer(), FakeClock()).review(intake, model, [block])
    assert [row.candidate_id for row in result] == ["c1", "c2"]
    assert [row.outcome for row in result] == ["invalid_answer", "not_answered"]
    assert all(row.assessment is None for row in result)


def test_candidate_inventory_is_reviewed_in_batches_of_128() -> None:
    class BatchReviewer:
        def __init__(self) -> None:
            self.batch_sizes: list[int] = []

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            candidates = payload["candidates"]
            self.batch_sizes.append(len(candidates))
            span = payload["sources"][0]["span"]
            parsed = request.response_schema.model_validate(
                {
                    "assessments": [
                        {
                            "candidate_id": item["candidate_id"],
                            "status": "supported",
                            "reason": "source",
                            "evidence": [span],
                            "claim_ids": [],
                        }
                        for item in candidates
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=1
            )

    block = Block(
        id="b",
        type="paragraph",
        text="business rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=13,
    )
    candidates = tuple(
        IntakeCandidate(
            candidate_id=f"c{index}", kind="cards", position=index, source_blocks=("b",)
        )
        for index in range(129)
    )
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=candidates
    )
    reviewer = BatchReviewer()
    result = CandidateReviewer(reviewer, FakeClock()).review(
        intake, {"cards": [{"id": str(index)} for index in range(129)]}, [block]
    )
    assert reviewer.batch_sizes == [128, 1]
    assert len(result) == 129
    assert all(row.outcome == "assessed" for row in result)
    assert {row.batch_id for row in result[:128]} == {1}
    assert result[-1].batch_id == 2


def test_oversized_candidate_does_not_prevent_review_of_smaller_candidate() -> None:
    def block(block_id: str, text: str) -> Block:
        return Block(
            id=block_id,
            type="paragraph",
            text=text,
            section_no="1",
            block_no="1",
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=len(text),
        )

    blocks = [block("large", "x" * 10000), block("small", "rule")]
    candidates = (
        IntakeCandidate(candidate_id="large", kind="cards", position=0, source_blocks=("large",)),
        IntakeCandidate(candidate_id="small", kind="cards", position=1, source_blocks=("small",)),
    )
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=candidates
    )
    result = CandidateReviewer(ValidReviewer(), FakeClock(), max_input_bytes=3000).review(
        intake, {"cards": [{"id": "1"}, {"id": "2"}]}, blocks
    )
    assert [row.outcome for row in result] == ["not_sent", "assessed"]


def test_disabled_candidate_is_not_sent_for_reactivation() -> None:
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
    candidate = IntakeCandidate(candidate_id="c", kind="cards", position=0, source_blocks=("b",))
    directive = OverrideDirective(index=0, action="disable", target_id="c")
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(candidate,),
        override_directives=(directive,),
    )
    result = CandidateReviewer(ValidReviewer(), FakeClock()).review(
        intake, {"cards": [{"id": "1"}]}, [block]
    )
    assert result[0].outcome == "overridden"
    assert result[0].assessment is None


def test_added_override_is_reviewed_as_a_proposal_with_lineage_id() -> None:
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
    directive = OverrideDirective(
        index=0, action="add", replacement_id="o1", source_pointer="rules_override.json#/0/card"
    )
    intake = AnalysisIntake(
        run_id="r",
        document_hash="h",
        inputs={},
        blocks=(),
        candidates=(),
        override_directives=(directive,),
    )
    result = CandidateReviewer(ValidReviewer(), FakeClock()).review(
        intake, {}, [block], override_bytes=b'[{"card": {"source_blocks": ["b"]}}]'
    )
    assert len(result) == 1
    assert result[0].candidate_id == "o1"
    assert result[0].outcome == "assessed"


def test_model_cannot_reference_source_claim_it_was_not_shown() -> None:
    class InventedClaimReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert payload["source_claims"] == []
            answer = request.response_schema.model_validate(
                {
                    "assessments": [
                        {
                            "candidate_id": "c",
                            "status": "supported",
                            "reason": "x",
                            "evidence": [payload["sources"][0]["span"]],
                            "claim_ids": ["not-shown"],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=answer, raw_text="", model="test", model_version="v1", duration_ms=0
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
    candidate = IntakeCandidate(candidate_id="c", kind="cards", position=0, source_blocks=("b",))
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=(candidate,)
    )
    other_span = EvidenceSpan(
        block_id="other", start=0, end=1, evidence_hash=f"sha256:{sha256_hex('x')}"
    )
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(SemanticClaim(claim_id="not-shown", revision=1, text="x", evidence=(other_span,)),),
    )
    result = CandidateReviewer(InventedClaimReviewer(), FakeClock()).review(
        intake, {"cards": [{}]}, [block], snapshot=snapshot
    )
    assert result[0].outcome == "invalid_answer"


def test_candidate_review_sends_compact_source_claims() -> None:
    class CompactReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert set(payload["source_claims"][0]) == {
                "claim_id",
                "text",
                "kind",
                "semantic_status",
                "evidence",
            }
            parsed = request.response_schema.model_validate({"assessments": []})
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="1", duration_ms=0
            )

    text = "A manager may approve an invoice."
    block = Block(
        id="b",
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text),
    )
    span = EvidenceSpan(
        block_id="b",
        start=0,
        end=len(text),
        evidence_hash=f"sha256:{sha256_hex(text)}",
    )
    claim = SemanticClaim(
        claim_id="claim-1",
        revision=1,
        text=text,
        kind="rule",
        evidence=(span,),
        semantic_status="supported",
        relevance="permission",
        encoding_status="structured",
        policy=PolicyClaim.model_validate(
            {
                "claim_id": "claim-1",
                "revision": 1,
                "scope": {"resource_id": "invoice", "action": "approve"},
                "effect": "allow",
                "evidence": [span.model_dump(mode="json")],
            }
        ),
    )
    candidate = IntakeCandidate(candidate_id="c", kind="cards", position=0, source_blocks=("b",))
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=(candidate,)
    )
    result = CandidateReviewer(CompactReviewer(), FakeClock()).review(
        intake,
        {"cards": [{"id": "one"}]},
        [block],
        snapshot=SemanticSnapshot(snapshot_id="s", claims=(claim,)),
    )
    assert result[0].outcome == "not_answered"


def test_related_distant_source_is_sent_with_candidate() -> None:
    class ContextReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert [item["span"]["block_id"] for item in payload["sources"]] == ["a", "b"]
            parsed = request.response_schema.model_validate({"assessments": []})
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=0
            )

    blocks = [
        Block(
            id=block_id,
            type="paragraph",
            text=text,
            section_no="1",
            block_no="1",
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=len(text),
        )
        for block_id, text in (("a", "user definition"), ("b", "user exception"))
    ]
    candidate = IntakeCandidate(
        candidate_id="c", kind="business_roles", position=0, source_blocks=("a",)
    )
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=(candidate,)
    )
    result = CandidateReviewer(ContextReviewer(), FakeClock()).review(
        intake, {"business_roles": [{"name": "user"}]}, blocks, related_sources={"c": ("b",)}
    )
    assert result[0].outcome == "not_answered"


def test_truncated_related_context_cannot_be_marked_supported() -> None:
    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            text="rule",
            section_no="1",
            block_no=str(i),
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=4,
        )
        for i in range(12)
    ]
    candidate = IntakeCandidate(candidate_id="c", kind="cards", position=0, source_blocks=("b0",))
    intake = AnalysisIntake(
        run_id="r", document_hash="h", inputs={}, blocks=(), candidates=(candidate,)
    )
    result = CandidateReviewer(ValidReviewer(), FakeClock()).review(
        intake,
        {"cards": [{}]},
        blocks,
        related_sources={"c": tuple(f"b{i}" for i in range(1, 12))},
    )
    assert result[0].assessment is not None
    assert result[0].assessment.status == "uncertain"
    assert result[0].omitted_context == tuple(f"b{i}" for i in range(5, 12))
