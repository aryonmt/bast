"""The source-first pass loads frozen inputs and persists a review audit."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block, DocumentBlocks
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.doc_analysis.source_review_pass import run_source_review_pass
from bast_agent.modules.stage import StageContext
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


class ContextReviewer:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        assert "candidate-marker" not in request.user_prompt
        windows = json.loads(request.user_prompt)["windows"]
        parsed = request.response_schema.model_validate(
            {
                "items": [
                    {
                        "window_id": item["window_id"],
                        "answer": {"disposition": "context_only", "claims": []},
                    }
                    for item in windows
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
        )


def test_source_first_pass_persists_unreviewed_candidate_inventory() -> None:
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
                text="text",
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
        "cards": [{"local_id": "candidate-marker"}],
    }
    store.write_json(RUN_ID, "blocks.json", blocks.model_dump(mode="json"))
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    ctx = StageContext(run_id=RUN_ID, store=store)
    result = run_source_review_pass(
        ctx, SourceReviewer(ContextReviewer(), FakeClock()), redact=lambda value: value
    )
    artifact = json.loads(store.read_text(RUN_ID, "source_review.json"))
    assert result.coverage_complete
    assert artifact["windows"][0]["model"] == "gemini-fake"
    assert artifact["prompt_hash"].startswith("sha256:")
    assert artifact["candidate_dispositions"][0]["status"] == "pending"
    assert not artifact["semantic_complete"]
