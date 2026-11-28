"""Unit tests for the stage registry."""

import pytest

from bast_agent.modules.registry import ALL_STAGES, STAGE_NAMES

pytestmark = pytest.mark.unit


def test_stage_names_are_unique_and_numbered_in_order():
    assert len(set(STAGE_NAMES)) == len(STAGE_NAMES) == 10
    assert [spec.number for spec in ALL_STAGES] == list(range(1, 11))


def test_only_ingest_is_implemented_for_now():
    implemented = [spec.name for spec in ALL_STAGES if spec.implemented]
    assert implemented == ["s01_ingest"]


def test_skip_reason_names_the_pending_tasks():
    extract = next(spec for spec in ALL_STAGES if spec.name == "s02_extract")
    assert extract.skip_reason == "not_implemented: tasks T04,T05 pending"
