"""Whole-document review produces evidenced issues without silently merging roles."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class Reviewer:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        assert [x["name"] for x in payload["symbols"]] == ["کاربر", "مدیر"]
        parsed = request.response_schema.model_validate(
            {
                "issues": [
                    {
                        "kind": "scope",
                        "candidate_ids": ["role1", "role2"],
                        "reason": "کاربر در این بند می‌تواند شامل مدیر باشد",
                        "evidence": [payload["sources"][0]["span"]],
                        "alternatives": ["کاربر مستقل است"],
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
        )


def test_global_issue_references_original_evidence_and_candidates() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="کاربر شامل مدیر است",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    symbols = tuple(
        SymbolOccurrence(
            candidate_id=candidate,
            kind="business_roles",
            local_id=local,
            name=name,
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        )
        for candidate, local, name in (("role1", "r1", "کاربر"), ("role2", "r2", "مدیر"))
    )
    result = GlobalReviewer(Reviewer(), FakeClock()).review(symbols, [block])
    assert result[0].outcome == "reviewed"
    assert result[0].batch_id == 1
    assert result[0].issues[0].candidate_ids == ("role1", "role2")
    assert result[0].issues[0].alternatives == ("کاربر مستقل است",)


def test_missing_lexical_match_does_not_discard_explicit_source() -> None:
    class EmptyReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert payload["sources"][0]["span"]["block_id"] == "b"
            parsed = request.response_schema.model_validate({"issues": []})
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=0
            )

    block = Block(
        id="b",
        type="paragraph",
        text="متن اصلی",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    symbol = SymbolOccurrence(
        candidate_id="c",
        kind="business_roles",
        local_id="r",
        name="نام استخراجی",
        aliases=(),
        source_blocks=("b",),
        occurrences=(),
    )
    audit = GlobalReviewer(EmptyReviewer(), FakeClock()).review((symbol,), (block,))
    assert audit[0].outcome == "reviewed"
