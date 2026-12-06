"""Unit tests for the stage registry."""

import pytest

from src.modules.registry import ALL_STAGES, STAGE_NAMES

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
        "s04_semantic_judge",
        "s05_matrix",
        "s06_system_map",
        "s07_objectives",
        "s08_agent_loop",
        "s09_adjudicator",
        "s10_report",
    ]


def test_document_analysis_and_scenario_gen_stages_are_registered_as_implemented():
    for name in ("s04_semantic_judge", "s05_matrix", "s06_system_map", "s07_objectives"):
        spec = next(s for s in ALL_STAGES if s.name == name)
        assert spec.implemented
