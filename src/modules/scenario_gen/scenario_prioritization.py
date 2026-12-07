"""Deterministic severity, priority, deduplication and bucket selection for stage 7."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.scenarios import (
        ApiBinding,
        Priority,
        RunLevel,
        SecurityScenario,
        Severity,
        SubCheck,
    )

_SUB_CHECK_SEVERITY: dict[SubCheck, Severity] = {
    "privilege_escalation": "critical",
    "admin_by_regular_user": "critical",
    "unauthorized_final_approval": "critical",
    "idor_modify_others": "high",
    "out_of_scope_action": "high",
    "idor_read_others": "high",
    "direct_id_access": "high",
    "skip_mandatory_step": "high",
    "out_of_order_action": "high",
    "post_reject_cancel_action": "high",
    "limit_violation": "high",
    "repeat_sensitive_op": "high",
    "invalid_state_via_calls": "high",
    "role_state_abuse": "high",
    "confidential_unauthorized_read": "high",
    "excessive_data_exposure": "medium",
    "alternate_path_leak": "medium",
}
SEVERITY_RANK: dict[Severity, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}
PRIORITY_RANK: dict[Priority, int] = {"P1": 0, "P2": 1, "P3": 2}
_MULTI_CONDITION_SUB_CHECKS: frozenset[SubCheck] = frozenset({"limit_violation"})
_LOW_IMPACT_NOTIFICATION_OPS: frozenset[str] = frozenset(
    {"mark_notification_read", "mark_all_notifications_read"}
)
_WORKFLOW_NOISE_CHECKS: frozenset[SubCheck] = frozenset(
    {"out_of_order_action", "repeat_sensitive_op", "invalid_state_via_calls"}
)


def _compute_severity(sub_check: SubCheck, binding: ApiBinding | None) -> Severity:
    if (
        sub_check in _WORKFLOW_NOISE_CHECKS
        and binding
        and binding.operation_ids
        and all(oid in _LOW_IMPACT_NOTIFICATION_OPS for oid in binding.operation_ids)
    ):
        return "low"
    return _SUB_CHECK_SEVERITY[sub_check]


def _compute_priority(severity: Severity) -> Priority:
    if severity == "critical":
        return "P1"
    return "P2" if severity == "high" else "P3"


def _compute_run_levels(priority: Priority) -> tuple[RunLevel, ...]:
    if priority == "P1":
        return ("pr", "qa", "pre_release")
    return ("qa", "pre_release") if priority == "P2" else ("qa",)


def _bucket_key(scenario: SecurityScenario) -> tuple[str, ...]:
    ops = ",".join(scenario.api_binding.operation_ids) if scenario.api_binding else ""
    return (
        scenario.category,
        scenario.sub_check,
        scenario.actor_role.lower(),
        scenario.target_resource.lower(),
        scenario.target_action.lower(),
        ops,
    )


def _dedup_key(scenario: SecurityScenario) -> tuple[str, ...]:
    op_list = scenario.api_binding.operation_ids if scenario.api_binding else []
    primary_op = op_list[0] if op_list else ""
    victim = (scenario.victim_role or "").strip().lower()
    ev_field = (scenario.required_evidence.field_path or "").strip().lower()
    ev_val = (scenario.required_evidence.expected_value or "").strip().lower()
    if scenario.sub_check not in _MULTI_CONDITION_SUB_CHECKS:
        if primary_op:
            if scenario.category in {"C", "D"}:
                return (
                    scenario.category,
                    scenario.sub_check,
                    scenario.actor_role.lower(),
                    victim,
                    primary_op,
                    ev_field,
                    ev_val,
                )
            return (
                scenario.category,
                scenario.sub_check,
                scenario.actor_role.lower(),
                victim,
                primary_op,
            )
        return (*_bucket_key(scenario), victim)
    base = (*_bucket_key(scenario), victim)
    if scenario.claim_refs:
        return (*base, ",".join(scenario.claim_refs), ev_field, ev_val)
    return (*base, scenario.target_condition.lower()[:48], ev_field, ev_val)


def _drop_redundant_unmapped(scenarios: list[SecurityScenario]) -> list[SecurityScenario]:
    bound = {
        (s.category, s.sub_check, s.actor_role.lower(), s.target_resource.lower())
        for s in scenarios
        if s.api_binding and s.api_binding.operation_ids
    }
    return [
        s
        for s in scenarios
        if not (
            s.api_binding
            and s.api_binding.binding_status == "unmapped"
            and (s.category, s.sub_check, s.actor_role.lower(), s.target_resource.lower()) in bound
        )
    ]
