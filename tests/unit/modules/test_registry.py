"""Unit tests for the stage registry."""

import pytest

from bast_agent.modules.registry import ALL_STAGES, STAGE_NAMES

pytestmark = pytest.mark.unit


def test_stage_names_are_unique_and_numbered_in_order():
    assert len(set(STAGE_NAMES)) == len(STAGE_NAMES) == 10
    assert [spec.number for spec in ALL_STAGES] == list(range(1, 11))


def test_probing_and_report_are_implemented_with_the_agent_loop_task():
    implemented = [spec.name for spec in ALL_STAGES if spec.implemented]
    assert implemented == [
        "s01_ingest",
        "s02_extract",
        "s03_structural_check",
        "s08_agent_loop",
        "s10_report",
    ]


def test_skip_reason_names_the_pending_tasks():
    semantic = next(spec for spec in ALL_STAGES if spec.name == "s04_semantic_judge")
    assert semantic.skip_reason == "not_implemented: tasks T05 pending"
