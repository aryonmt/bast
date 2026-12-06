"""Matrix-driven validation of the attacking role for unauthorized-access scenarios."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.scenarios import SecurityScenario
    from src.modules.scenario_gen.scenario_binding import BindingIndex

__all__ = ["unauthorized_attacker"]

DENIED_ACTION_CHECKS: frozenset[str] = frozenset(
    {
        "out_of_scope_action",
        "privilege_escalation",
        "admin_by_regular_user",
        "unauthorized_final_approval",
    }
)
RESTRICTED_READ_CHECKS: frozenset[str] = frozenset(
    {"confidential_unauthorized_read", "excessive_data_exposure", "alternate_path_leak"}
)
_ACCESS_CHECKS: frozenset[str] = frozenset(
    {"idor_read_others", "idor_modify_others", "direct_id_access", "alternate_path_leak"}
)


def same_role(first: str, second: str, index: BindingIndex) -> bool:
    """Return whether two role labels refer to the same mapped role."""
    low_a, low_b = first.lower(), second.lower()
    if low_a == low_b:
        return True
    accounts = index.roles_by_key.get(low_a)
    return bool(accounts) and accounts == index.roles_by_key.get(low_b)


def unauthorized_attacker(scenario: SecurityScenario, index: BindingIndex) -> str | None:
    """Reject a scenario whose attacker is a role the matrix allows to do the action."""
    key = (scenario.target_resource, scenario.target_action)
    peer = bool(scenario.victim_role) and same_role(
        scenario.victim_role or "", scenario.actor_role, index
    )
    if scenario.target_condition or peer:
        return None  # an allowed role may still attack beyond its branch, scope or condition
    if scenario.sub_check in _ACCESS_CHECKS:
        if key in index.public_scopes:
            return "resource_is_public"
        open_roles = index.unconditional_roles_by_key.get(key, ())
        if any(same_role(r, scenario.actor_role, index) for r in open_roles):
            return "actor_is_allowed_by_matrix"
    if scenario.sub_check in DENIED_ACTION_CHECKS:
        allowed = index.allowed_roles_by_key.get(key, ())
        if allowed and any(same_role(r, scenario.actor_role, index) for r in allowed):
            return "actor_is_allowed_by_matrix"
    if scenario.sub_check in RESTRICTED_READ_CHECKS:
        restricted = [
            r for cid in scenario.claim_refs for r in index.restricted_roles_by_claim.get(cid, ())
        ]
        if any(same_role(r, scenario.actor_role, index) for r in restricted):
            return "actor_is_authorized_reader"
    return None
