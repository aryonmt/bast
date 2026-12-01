"""Independent source review does not accept invented or absent evidence."""

import json
from typing import Any

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import WindowAnswer
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse, LlmUnavailableError
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class Reviewer:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        self.payloads.append(payload)
        if len(self.payloads) == 2:
            msg = "offline"
            raise LlmUnavailableError(msg)
        target = payload["windows"][0]
        span = target["review"]["target"]["span"]
        span["end"] += 1
        answer = request.response_schema.model_validate(
            {
                "items": [
                    {
                        "window_id": target["window_id"],
                        "answer": {
                            "disposition": "claims",
                            "claims": [
                                {
                                    "text": "invented",
                                    "kind": "rule",
                                    "evidence": [span],
                                    "semantic_status": "supported",
                                    "relevance": "permission",
                                    "encoding_status": "structured",
                                    "policy_draft": None,
                                }
                            ],
                        },
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=answer, raw_text="", model="test", model_version="1", duration_ms=0
        )


def test_invalid_citation_and_provider_error_remain_unreviewed() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="abcdef",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=6,
    )
    reviewer = Reviewer()
    result = SourceReviewer(reviewer, FakeClock(), max_chars=3, batch_size=1).review([block])
    assert [entry.outcome for entry in result] == ["invalid_answer", "provider_error"]
    assert all(entry.answer is None for entry in result)
    assert all("candidates" not in payload for payload in reviewer.payloads)


def test_source_windows_are_batched_but_each_target_keeps_its_own_result() -> None:
    class BatchReviewer:
        def __init__(self) -> None:
            self.calls = 0

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            self.calls += 1
            payload = json.loads(request.user_prompt)
            items = [
                {
                    "window_id": item["window_id"],
                    "answer": {"disposition": "context_only", "claims": []},
                }
                for item in payload["windows"]
            ]
            parsed = request.response_schema.model_validate({"items": items})
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
            )

    blocks = [
        Block(
            id=f"b{index}",
            type="paragraph",
            text="short",
            section_no="1",
            block_no=str(index),
            line_start=index,
            line_end=index,
            source_start_byte=0,
            source_end_byte=5,
        )
        for index in range(5)
    ]
    reviewer = BatchReviewer()
    result = SourceReviewer(reviewer, FakeClock(), batch_size=3).review(blocks)
    assert reviewer.calls == 2
    assert len(result) == 5
    assert [item.target.block_id for item in result] == [f"b{i}" for i in range(5)]
    assert all(item.outcome == "reviewed" for item in result)
    assert [item.batch_id for item in result] == [1, 1, 1, 2, 2]


def test_uncertain_answer_can_include_claims_without_being_treated_as_context() -> None:
    answer = WindowAnswer.model_validate(
        {
            "disposition": "uncertain",
            "claims": [
                {
                    "text": "محدوده مبهم است",
                    "kind": "ambiguity",
                    "evidence": [
                        {"block_id": "b", "start": 0, "end": 1, "evidence_hash": "sha256:test"}
                    ],
                    "semantic_status": "provisional",
                    "relevance": "unknown",
                    "encoding_status": "unresolved",
                    "policy_draft": None,
                }
            ],
        }
    )
    assert answer.disposition == "uncertain"
    assert len(answer.claims) == 1
