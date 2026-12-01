"""Stage 2 limits: consecutive failures stop the run, and pass 2 is split into bounded groups."""

from __future__ import annotations

from typing import Any

import pytest

from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.modules.doc_analysis.consolidation import (
    ConsolidationPatch,
    merge_sections,
)
from bast_agent.modules.doc_analysis.extract_limits import ExtractLimits
from bast_agent.modules.doc_analysis.llm_calls import BatchCaller
from bast_agent.modules.doc_analysis.patch_apply import apply_patch
from bast_agent.modules.doc_analysis.stage_state import CallPlan
from bast_agent.modules.stage import RunCancelled
from bast_agent.ports.llm_provider import (
    LlmFailureLimitError,
    LlmResponse,
    LlmUnavailableError,
)

pytestmark = pytest.mark.integration

RUN = "20261129T000000Z-000009"


class _Scripted:
    """Answers each call from a script: ``True`` is a valid answer, ``False`` a failure."""

    def __init__(self, script: list[bool]) -> None:
        self._script = list(script)

    def generate_structured(self, request):
        ok = self._script.pop(0)
        if ok:
            parsed = request.response_schema.model_validate({})
            return LlmResponse(
                parsed=parsed,
                raw_text="{}",
                model="fake",
                model_version="fake",
                duration_ms=0,
            )
        msg = "gateway answered HTTP 503"
        raise LlmUnavailableError(msg)


def _plan(batch_id: str) -> CallPlan:
    return CallPlan(
        pass_name="pass1_section",
        batch_id=batch_id,
        block_ids=["B-01-01"],
        oversized_counts={},
        system_prompt="system",
        user_prompt="user",
        prompt_hash="sha256:test",
    )


def _caller(tmp_path, script: list[bool], max_failed: int = 3) -> BatchCaller:  # type: ignore[no-untyped-def]
    store = FsRunStore(tmp_path)
    limits = ExtractLimits(max_retries=0, unavailable_retries=0, max_failed_attempts=max_failed)
    return BatchCaller(_Scripted(script), limits, CallProgress(store, RUN), None, "fake")


def test_a_success_resets_the_failure_count(tmp_path) -> None:  # type: ignore[no-untyped-def]
    caller = _caller(tmp_path, [False, False, True, False, False, True])

    outcomes = [
        caller.call(_plan(f"s0{i}"), SectionExtractionPayload)[0] is not None for i in range(6)
    ]

    assert outcomes == [False, False, True, False, False, True]


def test_three_failures_in_a_row_stop_the_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    caller = _caller(tmp_path, [False, False, False])

    for i in range(2):
        caller.call(_plan(f"s0{i}"), SectionExtractionPayload)
    with pytest.raises(LlmFailureLimitError):
        caller.call(_plan("s02"), SectionExtractionPayload)


def test_merge_keeps_one_item_per_name_and_rewrites_references() -> None:

    first = SectionExtractionPayload.model_validate(
        {
            "entities": [
                {
                    "local_id": "s01_entity_01",
                    "name": "پرونده  وام",
                    "description": "d",
                    "source_blocks": ["B-01-01"],
                }
            ],
            "business_roles": [
                {
                    "local_id": "s01_role_01",
                    "name": "مشتری",
                    "description": "d",
                    "source_blocks": ["B-01-02"],
                }
            ],
        }
    )
    second = SectionExtractionPayload.model_validate(
        {
            "entities": [
                {
                    "local_id": "s02_entity_01",
                    "name": "پرونده وام",
                    "description": "d",
                    "source_blocks": ["B-02-01"],
                }
            ],
            "business_roles": [
                {
                    "local_id": "s02_role_01",
                    "name": "مشتری",
                    "description": "d",
                    "source_blocks": ["B-02-03"],
                }
            ],
            "business_fields": [
                {
                    "local_id": "s02_field_01",
                    "entity_ref": "s02_entity_01",
                    "name": "مبلغ",
                    "description": "d",
                    "source_blocks": ["B-02-04"],
                }
            ],
        }
    )
    merged = merge_sections([("s01", first), ("s02", second)])

    assert [e.local_id for e in merged.entities] == ["s01_entity_01"]
    assert merged.entities[0].source_blocks == ["B-01-01", "B-02-01"]
    assert [r.local_id for r in merged.business_roles] == ["s01_role_01"]
    assert merged.business_fields[0].entity_ref == "s01_entity_01"


def test_cancel_is_still_checked_before_each_call(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FsRunStore(tmp_path)
    caller = BatchCaller(
        _Scripted([True]),
        ExtractLimits(),
        CallProgress(store, RUN),
        lambda: True,
        "fake",
    )
    with pytest.raises(RunCancelled):
        caller.call(_plan("s01"), SectionExtractionPayload)


def _limit_card(local_id: str) -> dict[str, Any]:
    """A numeric_limit card with its own business action, so it is valid before any link."""
    return {
        "local_id": local_id,
        "type": "numeric_limit",
        "target": {
            "kind": "execution_count",
            "resource_ref": "entity_01",
            "business_action": {"verb": "approve", "resource_ref": "entity_01", "label": "تأیید"},
        },
        "operator": "lte",
        "value": 3,
        "aggregation": "per_request",
        "applies_to_rule_refs": [],
        "source_blocks": ["B-01-01"],
        "source_links": [{"block_id": "B-01-01", "relation": "primary"}],
    }


def _card(local_id: str, blocks: list[str] | None = None) -> dict[str, Any]:
    """A valid role_permission card (the smallest shape the schema accepts)."""
    block = (blocks or ["B-01-01"])[0]
    return {
        "local_id": local_id,
        "type": "role_permission",
        "actor_roles": ["role_01"],
        "business_actions": [{"verb": "approve", "resource_ref": "entity_01", "label": "تأیید"}],
        "effect": "allow",
        "restrictions": [{"axis": "actor_allowlist", "closed": True}],
        "conditions": {"logic": "AND", "items": []},
        "source_blocks": blocks or ["B-01-01"],
        "source_links": [{"block_id": block, "relation": "primary"}],
    }


def test_patch_merges_cards_and_rewrites_references() -> None:

    payload = SectionExtractionPayload.model_validate(
        {
            "entities": [
                {
                    "local_id": "s01_entity_01",
                    "name": "پرونده",
                    "description": "d",
                    "source_blocks": ["B-01-01"],
                }
            ],
            "cards": [_card("s01_rule_01"), _card("s02_rule_01", blocks=["B-02-01"])],
            "block_coverage": [
                {"block_id": "B-02-01", "disposition": "has_rules", "rule_refs": ["s02_rule_01"]}
            ],
        }
    )
    patch = ConsolidationPatch.model_validate(
        {"card_merges": [{"keep": "s01_rule_01", "drop": ["s02_rule_01"]}]}
    )
    merged, _ = apply_patch(payload, patch)

    assert [c.local_id for c in merged.cards] == ["s01_rule_01"]
    assert merged.cards[0].source_blocks == ["B-01-01", "B-02-01"]
    assert merged.block_coverage[0].rule_refs == ["s01_rule_01"]


def test_patch_links_a_limit_to_its_rule() -> None:

    payload = SectionExtractionPayload.model_validate(
        {"cards": [_card("s01_rule_01"), _limit_card("s01_rule_02")]}
    )
    patch = ConsolidationPatch.model_validate(
        {"card_links": [{"card_id": "s01_rule_02", "applies_to_rule_refs": ["s01_rule_01"]}]}
    )
    merged, _ = apply_patch(payload, patch)

    limit = next(c for c in merged.cards if c.local_id == "s01_rule_02")
    assert limit.model_dump()["applies_to_rule_refs"] == ["s01_rule_01"]


@pytest.mark.parametrize(
    "patch_json",
    [
        {"card_merges": [{"keep": "s01_rule_01", "drop": ["invented"]}]},
        {"card_merges": [{"keep": "nope", "drop": ["s01_rule_01"]}]},
        {"card_merges": [{"keep": "s01_rule_01", "drop": ["s01_rule_01"]}]},
        {"card_links": [{"card_id": "s01_rule_01", "applies_to_rule_refs": ["s01_rule_01"]}]},
    ],
)
def test_patch_with_unknown_or_contradictory_ids_is_partly_skipped(
    patch_json: dict[str, Any],
) -> None:

    payload = SectionExtractionPayload.model_validate(
        {"cards": [_card("s01_rule_01"), _card("s01_rule_02")]}
    )
    result, skipped = apply_patch(payload, ConsolidationPatch.model_validate(patch_json))

    assert skipped
    assert [c.local_id for c in result.cards] == ["s01_rule_01", "s01_rule_02"]


def test_a_loop_of_merges_keeps_only_the_first_action() -> None:
    payload = SectionExtractionPayload.model_validate(
        {"cards": [_card("s01_rule_01"), _card("s01_rule_02")]}
    )
    patch = ConsolidationPatch.model_validate(
        {
            "card_merges": [
                {"keep": "s01_rule_01", "drop": ["s01_rule_02"]},
                {"keep": "s01_rule_02", "drop": ["s01_rule_01"]},
            ]
        }
    )
    result, skipped = apply_patch(payload, patch)

    assert skipped
    assert [c.local_id for c in result.cards] == ["s01_rule_01"]
