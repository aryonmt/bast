"""A policy review cannot claim independence from the same model."""

import pytest

from src.modules.doc_analysis.s4_repair_evidence import review_is_independent

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("proposer", "reviewer"),
    [
        (" gemini-3.5 ", "GEMINI-3.5"),
        (" ", "other"),
        ("other", "\t"),
    ],
)
def test_whitespace_cannot_fabricate_independent_model_identity(
    proposer: str, reviewer: str
) -> None:
    assert not review_is_independent(proposer, reviewer)


def test_same_model_and_missing_provenance_are_not_independent() -> None:
    assert not review_is_independent("gemini-3.5", "GEMINI-3.5")
    assert not review_is_independent(None, "gemini-3.5")
    assert review_is_independent("other-model", "gemini-3.5")
