"""Unit tests for the shared answer parser: every failed answer keeps its raw text and errors."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.answers import parse_answer
from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.ports.llm_provider import LlmOutputInvalidError

pytestmark = pytest.mark.unit


class _Answer(BaseModel):
    verdict: str
    count: int


def test_schema_failure_keeps_the_raw_text_and_names_the_fields() -> None:
    raw = '{"verdict": "ok", "count": "many"}'
    with pytest.raises(LlmOutputInvalidError) as failed:
        parse_answer(_Answer, raw)

    assert failed.value.raw_text == raw
    assert "count" in str(failed.value)
    assert "1 error(s)" in str(failed.value)


def test_text_that_is_not_json_keeps_the_raw_text() -> None:
    with pytest.raises(LlmOutputInvalidError) as failed:
        parse_answer(_Answer, "no json at all")

    assert failed.value.raw_text == "no json at all"
    assert str(failed.value).startswith("answer does not match the schema")


def test_a_structured_card_that_fails_is_kept_as_text_when_its_type_allows_it() -> None:
    card = {
        "type": "role_permission",
        "local_id": "rule_01",
        "representation": "structured",
        "source_blocks": ["B-01"],
        "source_links": [{"block_id": "B-01", "relation": "primary"}],
        "actor_roles": [],
        "business_actions": [],
        "effect": "allow",
        "unstructured_summary": "Everyone may read the branch list",
    }
    payload, dropped = parse_answer(SectionExtractionPayload, json.dumps({"cards": [card]}))

    (kept,) = payload.cards
    assert kept.representation == "text_only"
    assert "VALIDATION_DOWNGRADED" in kept.review_flags
    assert kept.unstructured_summary == "Everyone may read the branch list"
    assert any("kept as text_only" in note for note in dropped)
