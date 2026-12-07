"""Invalid extraction budgets must fail before invoking a model."""

from typing import Any

import pytest

from src.modules.doc_analysis.s2_extract_limits import ExtractLimits

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "values",
    [
        {"max_retries": -1},
        {"unavailable_retries": -1},
        {"max_failed_attempts": 0},
        {"temperature": float("nan")},
    ],
)
def test_extract_limits_reject_invalid_resource_settings(values: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ExtractLimits(**values)
