"""Role hints that tell the scenario model who may attack a claim."""

import pytest

from src.modules.scenario_gen.matrix_roles import claim_role_hint
from src.modules.scenario_gen.scenario_slicing import _compact_claim

pytestmark = pytest.mark.unit


def _claim(effect: str, *roles: str) -> dict[str, object]:
    return {
        "claim_id": "c1",
        "effect": effect,
        "scope": {"resource_id": "r", "action": "approve"},
        "predicates": [{"kind": "roles_required", "roles": list(roles)}] if roles else [],
    }


def test_deny_claim_names_the_forbidden_roles() -> None:
    assert claim_role_hint(_claim("deny", "clerk")) == {"denied_roles": ["clerk"]}


def test_allow_only_claim_names_the_only_permitted_roles() -> None:
    assert claim_role_hint(_claim("allow_only", "manager")) == {"only_these_roles_may": ["manager"]}


def test_claim_without_roles_has_no_hint() -> None:
    assert claim_role_hint(_claim("deny")) == {}
    assert claim_role_hint(_claim("require", "x")) == {}


def test_compact_claim_carries_the_hint() -> None:
    assert _compact_claim(_claim("deny", "clerk"))["role_hint"] == {"denied_roles": ["clerk"]}
