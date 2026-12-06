"""Unit tests for stage-7 scenario bindings and machine-checkable evidence."""

import pytest

from src.domain.scenarios import RequiredEvidence, ScenarioDraft
from src.modules.scenario_gen.scenario_binding import (
    BindingIndex,
    bind_to_api,
    build_binding_index,
    sanitize_evidence,
)

pytestmark = pytest.mark.unit


def _draft(**overrides: object) -> ScenarioDraft:
    values: dict[str, object] = {
        "category": "B",
        "sub_check": "idor_modify_others",
        "title": "تغییر رکورد کاربر دیگر",
        "actor_role": "vendor",
        "target_resource": "vendor",
        "target_action": "update",
        "expected_behavior": "سامانه باید تغییر را رد کند",
        "required_evidence": RequiredEvidence(
            evidence_type="field_changed", description="فیلد رکورد تغییر کند"
        ),
    }
    values.update(overrides)
    return ScenarioDraft.model_validate(values)


def _index() -> BindingIndex:
    return build_binding_index(
        system_map={
            "operation_mappings": [
                {
                    "resource_id": "vendor",
                    "action": "update",
                    "operation_ids": ["get_vendor", "patch_vendor"],
                },
                {"resource_id": "vendor", "action": "read", "operation_ids": ["get_vendor"]},
            ],
            "role_mappings": [
                {
                    "role_id": "vendor_role",
                    "role_name": "vendor",
                    "account_usernames": ["vendor_a", "vendor_b"],
                },
                {"role_id": "buyer_role", "role_name": "buyer", "account_usernames": ["buyer_1"]},
                {
                    "role_id": "manager_role",
                    "role_name": "manager",
                    "account_usernames": ["manager_1"],
                },
            ],
        },
        api_catalog={
            "operations": [
                {"operation_id": "get_vendor", "method": "GET"},
                {"operation_id": "patch_vendor", "method": "PATCH"},
                {"operation_id": "approve_vendor", "method": "POST"},
            ]
        },
        matrix={
            "claims": [
                {
                    "scope": {"resource_id": "vendor", "action": "approve"},
                    "closed_roles": {"allowed": ["manager"]},
                }
            ]
        },
    )


def test_binding_prefers_write_operation_and_assigns_peer_victim() -> None:
    binding = bind_to_api(_draft(), _index())

    assert binding.operation_ids == ["patch_vendor"]
    assert binding.attacker_account == "vendor_a"
    assert binding.victim_account == "vendor_b"
    assert binding.victim_account_usernames == ["vendor_a", "vendor_b"]


def test_evidence_uses_inferred_get_baseline_and_drops_vague_value() -> None:
    draft = _draft(
        required_evidence=RequiredEvidence(
            evidence_type="field_changed",
            description="وضعیت رکورد تغییر کند",
            field_path="status",
            expected_value="changed",
            baseline_read_op="patch_vendor",
        )
    )

    evidence = sanitize_evidence(draft, draft.required_evidence, _index())

    assert evidence.expected_value is None
    assert evidence.baseline_read_op == "get_vendor"


def test_authorized_role_gets_positive_control_for_workflow_scenario() -> None:
    draft = _draft(
        category="C",
        sub_check="post_reject_cancel_action",
        actor_role="manager",
        target_action="approve",
    )
    binding = bind_to_api(
        draft,
        build_binding_index(
            system_map={
                "operation_mappings": [
                    {
                        "resource_id": "vendor",
                        "action": "approve",
                        "operation_ids": ["approve_vendor"],
                    }
                ],
                "role_mappings": [
                    {
                        "role_id": "manager_role",
                        "role_name": "manager",
                        "account_usernames": ["manager_1"],
                    }
                ],
            },
            api_catalog={"operations": [{"operation_id": "approve_vendor", "method": "POST"}]},
            matrix={
                "claims": [
                    {
                        "scope": {"resource_id": "vendor", "action": "approve"},
                        "closed_roles": {"allowed": ["manager"]},
                    }
                ]
            },
        ),
    )

    assert binding.control_check is not None
    assert binding.control_check.role == "manager"
    assert binding.control_check.operation_id == "approve_vendor"
    assert binding.control_check.expect_status == [200, 201]
