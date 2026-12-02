"""The source-first pass loads frozen inputs and persists a review audit."""

import json
from typing import Literal

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block, DocumentBlocks
from bast_agent.modules.doc_analysis.analysis_intake import build_intake
from bast_agent.modules.doc_analysis.s04_semantic_judge import SemanticJudgeStage
from bast_agent.modules.doc_analysis.s05_matrix import MatrixStage
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.modules.doc_analysis.source_review_pass import run_source_review_pass
from bast_agent.modules.stage import StageContext
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


class ContextReviewer:
    def __init__(self, disposition: Literal["context_only", "uncertain"] = "context_only") -> None:
        self.disposition = disposition

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        assert "candidate-marker" not in request.user_prompt
        windows = json.loads(request.user_prompt)["windows"]
        parsed = request.response_schema.model_validate(
            {
                "items": [
                    {
                        "window_id": item["window_id"],
                        "answer": {"disposition": self.disposition, "claims": []},
                    }
                    for item in windows
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
        )


class DraftReviewer:
    def __init__(self, confirmation: str) -> None:
        self.confirmation = confirmation
        self.purposes: list[str] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.purposes.append(request.purpose)
        payload = json.loads(request.user_prompt)
        if request.purpose == "review_business_document_source":
            window = payload["windows"][0]
            body = {
                "items": [
                    {
                        "window_id": window["window_id"],
                        "answer": {
                            "disposition": "claims",
                            "claims": [
                                {
                                    "text": "Reviewers may approve the document.",
                                    "kind": "rule",
                                    "evidence": [window["review"]["target"]["span"]],
                                    "semantic_status": (
                                        "provisional"
                                        if self.confirmation == "ambiguous_source"
                                        else "supported"
                                    ),
                                    "relevance": "permission",
                                    "encoding_status": "structured",
                                    "policy_draft": None
                                    if self.confirmation in {"fallback", "unrepresented"}
                                    else {
                                        "scope": {"resource_id": "document", "action": "approve"},
                                        "effect": "allow",
                                        "predicates": [
                                            {
                                                "kind": "roles_required",
                                                "roles": ["reviewer"],
                                                "mode": "any",
                                            }
                                        ],
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        elif request.purpose == "encode_document_policies":
            [claim] = payload["claims"]
            body = {
                "items": [
                    {
                        "claim_id": claim["claim_id"],
                        "resource_id": "document",
                        "action": "approve",
                        "effect": "allow",
                        "roles": ["reviewer"],
                        "unrepresented": (
                            ["missing field"] if self.confirmation == "unrepresented" else []
                        ),
                    }
                ]
            }
        else:
            assert request.purpose == "review_global_inventory"
            [claim] = payload["policy_claims"]
            revision = claim["revision"] + int(self.confirmation == "stale")
            evidence = claim["evidence"]
            if self.confirmation == "partial_evidence":
                evidence = [{**evidence[0], "end": evidence[0]["end"] - 1}]
            body = {
                "policy_confirmations": (
                    []
                    if self.confirmation == "omitted"
                    else [
                        {
                            "claim_id": claim["claim_id"],
                            "revision": revision,
                            "evidence": evidence,
                        }
                    ]
                )
            }
        return LlmResponse(
            parsed=request.response_schema.model_validate(body),
            raw_text="",
            model="gemini-fake",
            model_version="v1",
            duration_ms=1,
        )


def _frozen_inputs(*, with_candidate: bool) -> StageContext:
    store = InMemoryRunStore()
    text = "Reviewers may approve the document."
    blocks = DocumentBlocks(
        run_id=RUN_ID,
        document_hash="h",
        document_bytes=len(text),
        unicode_policy_version="1",
        blocks=[
            Block(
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
        ],
    )
    model = {
        "schema_version": "1.0",
        "run_id": RUN_ID,
        "document_hash": "h",
        "cards": [{"local_id": "candidate-marker"}] if with_candidate else [],
    }
    store.write_json(RUN_ID, "blocks.json", blocks.model_dump(mode="json"))
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    return StageContext(run_id=RUN_ID, store=store)


def test_source_first_pass_persists_unreviewed_candidate_inventory() -> None:
    ctx = _frozen_inputs(with_candidate=True)
    result = run_source_review_pass(
        ctx, SourceReviewer(ContextReviewer(), FakeClock()), redact=lambda value: value
    )
    artifact = json.loads(ctx.store.read_text(RUN_ID, "source_review.json"))
    assert result.coverage_complete
    assert artifact["windows"][0]["model"] == "gemini-fake"
    assert artifact["prompt_hash"].startswith("sha256:")
    assert artifact["candidate_dispositions"][0]["status"] == "pending"
    assert not artifact["semantic_complete"]


@pytest.mark.parametrize("disposition", ["context_only", "uncertain"])
def test_empty_answer_does_not_hide_semantic_uncertainty(
    disposition: Literal["context_only", "uncertain"],
) -> None:
    ctx = _frozen_inputs(with_candidate=False)
    reviewer = ContextReviewer(disposition)
    semantic = SemanticJudgeStage(reviewer, reviewer, FakeClock(), lambda value: value)
    semantic.run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    review = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    assert review["coverage_complete"] is True
    assert review["semantic_complete"] is (disposition == "context_only")
    assert matrix["global_incomplete"] is (disposition == "uncertain")
    if disposition == "uncertain":
        assert review["unresolved"] == ["source_window:b:0:uncertain"]


@pytest.mark.parametrize(
    "confirmation",
    [
        "explicit",
        "omitted",
        "stale",
        "partial_evidence",
        "ambiguous_source",
        "fallback",
        "unrepresented",
    ],
)
def test_source_only_policy_needs_an_explicit_matching_global_confirmation(
    confirmation: str,
) -> None:
    ctx = _frozen_inputs(with_candidate=False)
    provider = DraftReviewer(confirmation)
    stage = SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value)
    stage.run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    expected_calls = ["review_business_document_source"]
    if confirmation in {"fallback", "unrepresented"}:
        expected_calls.append("encode_document_policies")
    if confirmation not in {"ambiguous_source", "unrepresented"}:
        expected_calls.append("review_global_inventory")
    assert provider.purposes == expected_calls
    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    confirmed = confirmation in {"explicit", "fallback"}
    assert len(matrix["claims"]) == int(confirmed)
    assert matrix["global_incomplete"] is (not confirmed)
    if confirmed:
        assert matrix["claims"][0]["predicates"][0]["roles"] == ["reviewer"]
        report = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
        [audit] = report["global_reviews"]
        [verified] = audit["policy_confirmations"]
        assert verified["claim_id"] == matrix["claims"][0]["claim_id"]
