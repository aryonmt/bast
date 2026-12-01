"""Offline source-first and candidate reconciliation sequencing."""

import json
from typing import Any

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block, DocumentBlocks
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.doc_analysis.candidate_reconciliation import CandidateReviewer
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer
from bast_agent.modules.doc_analysis.semantic_preliminary import run_preliminary_review
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.stage import StageContext
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


class Reviewer:
    def __init__(self) -> None:
        self.purposes: list[str] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.purposes.append(request.purpose)
        payload = json.loads(request.user_prompt)
        data: dict[str, Any]
        if request.purpose == "review_business_document_source":
            assert "candidates" not in payload
            data = {
                "items": [
                    {
                        "window_id": item["window_id"],
                        "answer": {"disposition": "context_only", "claims": []},
                    }
                    for item in payload["windows"]
                ]
            }
        elif request.purpose == "reconcile_candidates":
            data = {
                "assessments": [
                    {
                        "candidate_id": payload["candidates"][0]["candidate_id"],
                        "status": "uncertain",
                        "reason": "needs global review",
                        "evidence": [payload["sources"][0]["span"]],
                        "claim_ids": [],
                    }
                ]
            }
        else:
            data = {"issues": []}
        return LlmResponse(
            parsed=request.response_schema.model_validate(data),
            raw_text="",
            model="gemini-fake",
            model_version="v1",
            duration_ms=0,
        )


def test_source_first_review_precedes_reconciliation_and_preserves_partial_status() -> None:
    store = InMemoryRunStore()
    blocks = DocumentBlocks(
        run_id=RUN_ID,
        document_hash="h",
        document_bytes=4,
        unicode_policy_version="1",
        blocks=[
            Block(
                id="b",
                type="paragraph",
                text="user",
                section_no="1",
                block_no="1",
                line_start=1,
                line_end=1,
                source_start_byte=0,
                source_end_byte=4,
            )
        ],
    )
    model = {
        "schema_version": "1.0",
        "run_id": RUN_ID,
        "document_hash": "h",
        "business_roles": [
            {"local_id": "r1", "name": "user", "description": "user", "source_blocks": ["b"]}
        ],
    }
    store.write_json(RUN_ID, "blocks.json", blocks.model_dump(mode="json"))
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    provider = Reviewer()
    clock = FakeClock()
    result = run_preliminary_review(
        StageContext(run_id=RUN_ID, store=store),
        SourceReviewer(provider, clock),
        CandidateReviewer(provider, clock),
        GlobalReviewer(provider, clock),
        redact=lambda value: value,
    )
    assert provider.purposes == [
        "review_business_document_source",
        "reconcile_candidates",
        "review_global_inventory",
    ]
    assessment = result.assessments[0].assessment
    assert assessment is not None
    assert assessment.status == "uncertain"
    assert not result.semantic_complete
    assert result.global_reviews[0].outcome == "reviewed"
    assert json.loads(store.read_text(RUN_ID, "reconciliation.json"))["semantic_complete"] is False
