"""Claims the drafting pass cannot send stay visible as not sent."""

import pytest
from pydantic import BaseModel

from src.domain.blocks import Block
from src.domain.document_review import EvidenceSpan
from src.domain.semantic_model import SemanticClaim, SemanticSnapshot, SourceReviewAudit
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis import s4_policy_drafting as policy_drafting
from src.ports.llm_provider import LlmRequest, LlmResponse

pytestmark = pytest.mark.unit

TEXT = "فقط مالک می‌تواند آگهی را ثبت کند."


class _EmptyProvider:
    def __init__(self) -> None:
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        return LlmResponse(
            parsed=request.response_schema.model_validate({"items": []}),
            raw_text="",
            model="fake",
            model_version="v1",
            duration_ms=0,
        )


def _source(count: int) -> tuple[SourceReviewAudit, list[Block]]:
    blocks, claims = [], []
    for number in range(count):
        block_id = f"B-01-{number:02d}"
        blocks.append(
            Block(
                id=block_id,
                type="paragraph",
                text=TEXT,
                section_no="1",
                block_no=str(number),
                line_start=number + 1,
                line_end=number + 1,
                source_start_byte=0,
                source_end_byte=10,
            )
        )
        span = EvidenceSpan(
            block_id=block_id,
            start=0,
            end=len(TEXT),
            evidence_hash=f"sha256:{sha256_hex(TEXT)}",
        )
        claims.append(
            SemanticClaim(
                claim_id=f"C-{number}",
                revision=1,
                text=TEXT,
                evidence=(span,),
                semantic_status="provisional",
                relevance="permission",
                encoding_status="unresolved",
            )
        )
    source = SourceReviewAudit(
        run_id="r1",
        document_hash="doc1",
        intake_digest="d1",
        prompt_hash="p1",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="S-1", claims=tuple(claims)),
        encodable_policy_ids=tuple(claim.claim_id for claim in claims),
    )
    return source, blocks


def test_claims_left_after_call_budget_are_recorded_as_not_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(policy_drafting, "_BATCH_SIZE", 1)
    monkeypatch.setattr(policy_drafting, "_MAX_CALLS", 1)
    source, blocks = _source(3)
    provider = _EmptyProvider()

    batches = policy_drafting.encode_policy_drafts(source, blocks, provider)

    assert provider.calls == 1
    unsent = [batch for batch in batches if batch.outcome == "not_sent"]
    assert sorted(cid for batch in unsent for cid in batch.claim_ids) == ["C-1", "C-2"]


def test_claim_too_large_for_one_request_is_recorded_as_not_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(policy_drafting, "_MAX_INPUT_BYTES", 10)
    source, blocks = _source(1)
    provider = _EmptyProvider()

    batches = policy_drafting.encode_policy_drafts(source, blocks, provider)

    assert provider.calls == 0
    assert [(batch.claim_ids, batch.outcome) for batch in batches] == [(("C-0",), "not_sent")]
