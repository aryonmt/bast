"""A policy review cannot claim independence from the same model."""

import pytest

from bast_agent.modules.doc_analysis.repair_evidence import review_is_independent

pytestmark = pytest.mark.unit


def test_same_model_and_missing_provenance_are_not_independent() -> None:
    assert not review_is_independent("gemini-3.5", "GEMINI-3.5")
    assert not review_is_independent(None, "gemini-3.5")
    assert review_is_independent("other-model", "gemini-3.5")
