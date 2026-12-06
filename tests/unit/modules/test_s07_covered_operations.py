"""Gap-closure slices must target operations no accepted scenario covers."""

import pytest

from src.domain.scenarios import ApiBinding, RequiredEvidence, SecurityScenario
from src.modules.scenario_gen.s07_objectives import _covered_operation_ids

pytestmark = pytest.mark.unit


def _scenario(binding: ApiBinding | None) -> SecurityScenario:
    return SecurityScenario(
        id="SCN-001",
        category="A",
        sub_check="out_of_scope_action",
        title="t",
        source_kind="matrix_claim",
        actor_role="r",
        target_resource="e",
        target_action="a",
        expected_behavior="x",
        required_evidence=RequiredEvidence(evidence_type="state_is", description="d"),
        api_binding=binding,
    )


def test_only_operations_of_accepted_scenarios_count_as_covered() -> None:
    scenarios = (
        _scenario(ApiBinding(operation_ids=["op_a", "op_b"], binding_status="bound")),
        _scenario(None),
        _scenario(ApiBinding(operation_ids=[], binding_status="unmapped")),
    )

    assert _covered_operation_ids(scenarios) == {"op_a", "op_b"}
