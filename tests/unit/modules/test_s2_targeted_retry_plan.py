"""The targeted stage-2 retry tells the model why its rules were dropped."""

import pytest

from src.modules.doc_analysis.s2_llm_calls import targeted_plan
from src.modules.doc_analysis.s2_stage_state import CallPlan

pytestmark = pytest.mark.unit


def _plan() -> CallPlan:
    return CallPlan(
        pass_name="pass1_section",
        batch_id="s01_p01",
        block_ids=["B-01-09"],
        oversized_counts={},
        system_prompt="system",
        user_prompt="user",
        prompt_hash="sha256:x",
    )


def test_retry_prompt_lists_the_reference_errors_that_dropped_rules() -> None:
    dropped = ["dropped: Card rule_09 references unknown entity entity_99", "attempt 1: noise"]

    plan = targeted_plan(_plan(), [("B-01-09", "reason")], dropped)

    assert "Card rule_09 references unknown entity entity_99" in plan.user_prompt
    assert "attempt 1: noise" not in plan.user_prompt


def test_retry_prompt_is_unchanged_without_drop_notes() -> None:
    assert (
        "Dropped rules and why" not in targeted_plan(_plan(), [("B-01-09", "reason")]).user_prompt
    )
