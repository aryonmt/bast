"""Not-applicable sub-checks that the matrix itself contradicts are asked again."""

from typing import Any

import pytest

from src.modules.scenario_gen.scenario_contested import contested_claims

pytestmark = pytest.mark.unit


def _claim(claim_id: str, effect: str, action: str = "accept", **extra: Any) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "effect": effect,
        "scope": {"resource_id": "offer", "action": action},
        **extra,
    }


def test_state_requirement_contradicts_a_not_applicable_state_check() -> None:
    matrix = {
        "claims": [
            _claim("c1", "require", facts=[{"fact": "state", "expected": "active"}]),
            _claim("c2", "deny", roles=["agent"]),
        ]
    }

    found = contested_claims(matrix, {"out_of_order_action"})

    assert [claim["claim_id"] for claim in found["out_of_order_action"]] == ["c1"]


def test_ownership_fact_contradicts_not_applicable_idor() -> None:
    matrix = {"claims": [_claim("c1", "allow", predicates=[{"fact": "actor_is_owner"}])]}

    found = contested_claims(matrix, {"idor_modify_others", "limit_violation"})

    assert list(found) == ["idor_modify_others"]


def test_unrelated_not_applicable_checks_are_left_alone() -> None:
    matrix = {"claims": [_claim("c1", "deny", roles=["agent"])]}

    assert contested_claims(matrix, {"limit_violation"}) == {}


def test_role_restricted_claims_contradict_not_applicable_privilege_checks() -> None:
    matrix = {
        "claims": [
            _claim("c1", "deny", action="approve", roles=["agent"]),
            _claim("c2", "allow", action="read", roles=["agent"]),
        ]
    }

    found = contested_claims(matrix, {"unauthorized_final_approval", "privilege_escalation"})

    assert [claim["claim_id"] for claim in found["unauthorized_final_approval"]] == ["c1"]
    assert [claim["claim_id"] for claim in found["privilege_escalation"]] == ["c1"]
