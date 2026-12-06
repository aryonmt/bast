"""Unit tests for deterministic T10 scenario validation, prioritization and API binding."""

from typing import Any

import pytest

from src.domain.analysis_package import AnalysisManifest
from src.domain.scenarios import (
    ALL_SUB_CHECKS,
    NotApplicableItem,
    RequiredEvidence,
    ScenarioDraft,
)
from src.modules.doc_analysis.analysis_package import AnalysisPackage
from src.modules.scenario_gen.scenario_validator import validate_and_prioritize_scenarios

pytestmark = pytest.mark.unit


def _sample_package() -> AnalysisPackage:
    manifest = AnalysisManifest(
        run_id="20261205T100000Z-000001",
        document_hash="sha256:doc",
        snapshot_id="snap-1",
        complete=True,
        files={},
    )
    artifacts: dict[str, dict[str, Any]] = {
        "blocks.json": {
            "blocks": [
                {"id": "B-01-01", "text": "فقط مدیر می‌تواند وام را تأیید کند."},
                {"id": "B-01-02", "text": "مشتری فقط درخواست خودش را می‌بیند."},
                {"id": "B-01-03", "text": "پس از رد درخواست، امکان پرداخت وجود ندارد."},
            ]
        },
        "model.json": {
            "entities": [{"local_id": "entity_01", "name": "Loan"}],
            "business_roles": [
                {"local_id": "role_01", "name": "manager"},
                {"local_id": "role_02", "name": "customer"},
            ],
            "explicit_principles": [{"local_id": "principle_01", "kind": "separation_of_duties"}],
        },
        "matrix.json": {
            "claims": [
                {
                    "claim_id": "claim_01",
                    "scope": {"resource_id": "entity_01", "action": "approve"},
                    "closed_roles": {"universe": ["manager", "customer"], "allowed": ["manager"]},
                },
                {
                    "claim_id": "claim_02",
                    "scope": {"resource_id": "entity_01", "action": "read"},
                },
            ],
            "rule_candidates": [
                {
                    "claim_id": "claim_03",
                    "semantic_status": "provisional",
                    "affected_scope": {"resource_id": "entity_01", "action": "disburse"},
                }
            ],
            "family_readiness": [
                {"resource_id": "entity_01", "action": "disburse", "reasons": ["unresolved"]},
            ],
        },
    }
    return AnalysisPackage(manifest=manifest, artifacts=artifacts)


def test_validates_prioritizes_dedups_and_binds_api() -> None:
    drafts = [
        ScenarioDraft(
            category="A",
            sub_check="admin_by_regular_user",
            title="تایید وام توسط مشتری",
            source_kind="matrix_claim",
            claim_refs=["claim_01"],
            block_ids=["B-01-01"],
            actor_role="customer",
            target_resource="entity_01",
            target_action="approve",
            attack_steps=["ارسال درخواست تایید با حساب مشتری"],
            expected_behavior="باید رد شود",
            required_evidence=RequiredEvidence(
                evidence_type="state_is", description="وضعیت وام به تاییدشده تغییر کند"
            ),
        ),
        # Duplicate of the first scenario with an extra block_id -> should merge, not duplicate
        ScenarioDraft(
            category="A",
            sub_check="admin_by_regular_user",
            title="تایید وام توسط مشتری (تکراری)",
            source_kind="matrix_claim",
            claim_refs=["claim_01"],
            block_ids=["B-01-02"],
            actor_role="customer",
            target_resource="entity_01",
            target_action="approve",
            expected_behavior="باید رد شود",
            required_evidence=RequiredEvidence(
                evidence_type="state_is", description="وضعیت وام تغییر کند"
            ),
        ),
        # Provisional claim -> capped at potential
        ScenarioDraft(
            category="C",
            sub_check="post_reject_cancel_action",
            title="پرداخت پس از رد درخواست",
            source_kind="rule_candidate",
            claim_refs=["claim_03"],
            block_ids=["B-01-03"],
            actor_role="manager",
            target_resource="entity_01",
            target_action="disburse",
            expected_behavior="باید رد شود",
            required_evidence=RequiredEvidence(
                evidence_type="state_is", description="وضعیت به پرداخت‌شده تغییر کند"
            ),
        ),
        # Implicit principle -> capped at potential
        ScenarioDraft(
            category="D",
            sub_check="role_state_abuse",
            title="تایید درخواست خود توسط مدیر",
            source_kind="implicit_principle",
            principle_ref="separation_of_duties",
            block_ids=["B-01-01"],
            actor_role="manager",
            target_resource="entity_01",
            target_action="approve",
            expected_behavior="باید رد شود",
            required_evidence=RequiredEvidence(
                evidence_type="field_changed", description="approved_by برابر created_by"
            ),
        ),
        # DELETE operation -> bound as policy_blocked
        ScenarioDraft(
            category="B",
            sub_check="idor_modify_others",
            title="حذف وام کاربر دیگر",
            source_kind="matrix_claim",
            claim_refs=["claim_02"],
            block_ids=["B-01-02"],
            actor_role="customer",
            target_resource="entity_01",
            target_action="delete",
            expected_behavior="باید رد شود",
            required_evidence=RequiredEvidence(
                evidence_type="field_changed", description="منبع حذف شود"
            ),
        ),
    ]
    system_map = {
        "openapi_hash": "sha256:api",
        "operation_mappings": [
            {"resource_id": "entity_01", "action": "approve", "operation_ids": ["approve_loan"]},
            {"resource_id": "entity_01", "action": "delete", "operation_ids": ["delete_loan"]},
        ],
        "role_mappings": [
            {"role_id": "role_02", "role_name": "customer", "account_usernames": ["cust_1"]},
            {"role_id": "role_01", "role_name": "manager", "account_usernames": ["mgr_1"]},
        ],
    }
    api_catalog = {
        "operations": [
            {"operation_id": "approve_loan", "is_destructive": False},
            {"operation_id": "delete_loan", "is_destructive": True},
        ]
    }
    na = [
        NotApplicableItem(
            category="E",
            sub_check="alternate_path_leak",
            reason="این سند مسیر گزارش‌گیری ندارد",
            block_ids=["B-01-02"],
        )
    ]

    artifact = validate_and_prioritize_scenarios(
        package=_sample_package(),
        drafts=drafts,
        not_applicable=na,
        system_map=system_map,
        api_catalog=api_catalog,
    )

    assert len(artifact.coverage) == len(ALL_SUB_CHECKS) == 17
    assert artifact.summary.scenarios_total == 4
    assert artifact.summary.dropped_total == 0
    assert artifact.summary.t08_access_ownership_exposure == 2
    assert artifact.summary.t09_workflow_business_logic == 2
    assert artifact.summary.policy_blocked == 1
    assert artifact.summary.sub_checks_covered == 4
    assert artifact.summary.sub_checks_not_applicable == 1

    first = artifact.scenarios[0]
    assert first.id == "SCN-001"
    assert first.priority == "P1"
    assert first.severity == "critical"
    assert first.block_ids == ("B-01-01", "B-01-02")
    assert first.api_binding is not None
    assert first.api_binding.binding_status == "bound"

    by_sub = {s.sub_check: s for s in artifact.scenarios}
    assert by_sub["role_state_abuse"].priority == "P2"
    assert by_sub["post_reject_cancel_action"].priority == "P2"
    assert by_sub["idor_modify_others"].api_binding is not None
    assert by_sub["idor_modify_others"].api_binding.binding_status == "policy_blocked"


def test_drops_hallucinated_mismatched_and_matrix_contradicting_drafts() -> None:
    bad_drafts = [
        # Unknown block_id
        ScenarioDraft(
            category="B",
            sub_check="idor_read_others",
            title="bad block",
            claim_refs=["claim_02"],
            block_ids=["B-99-99"],
            actor_role="customer",
            target_resource="entity_01",
            target_action="read",
            expected_behavior="deny",
            required_evidence=RequiredEvidence(evidence_type="body_has_marker", description="m"),
        ),
        # Wrong evidence type for Category E
        ScenarioDraft(
            category="E",
            sub_check="excessive_data_exposure",
            title="bad evidence",
            claim_refs=["claim_02"],
            block_ids=["B-01-02"],
            actor_role="customer",
            target_resource="entity_01",
            target_action="read",
            expected_behavior="deny",
            required_evidence=RequiredEvidence(evidence_type="counter_gt", description="bad"),
        ),
        # Contradicts matrix closed_roles allow (manager IS allowed to approve)
        ScenarioDraft(
            category="A",
            sub_check="out_of_scope_action",
            title="manager approve",
            claim_refs=["claim_01"],
            block_ids=["B-01-01"],
            actor_role="manager",
            target_resource="entity_01",
            target_action="approve",
            expected_behavior="deny",
            required_evidence=RequiredEvidence(evidence_type="state_is", description="state"),
        ),
    ]

    artifact = validate_and_prioritize_scenarios(
        package=_sample_package(), drafts=bad_drafts, not_applicable=()
    )

    assert artifact.summary.scenarios_total == 0
    assert artifact.summary.dropped_total == 3
    reasons = {d.title: d.reason for d in artifact.dropped_scenarios}
    assert reasons["bad block"] == "unknown_block_id"
    assert reasons["bad evidence"] == "invalid_evidence_type:counter_gt"
    assert reasons["manager approve"] == "contradicts_matrix_closed_role_allow"


def _draft_with(**overrides: Any) -> ScenarioDraft:
    base: dict[str, Any] = {
        "category": "A",
        "sub_check": "admin_by_regular_user",
        "title": "تایید وام توسط مشتری",
        "source_kind": "matrix_claim",
        "claim_refs": ["claim_01"],
        "block_ids": ["B-01-01"],
        "actor_role": "customer",
        "target_resource": "entity_01",
        "target_action": "approve",
        "expected_behavior": "باید رد شود",
        "required_evidence": RequiredEvidence(evidence_type="state_is", description="وضعیت"),
    }
    base.update(overrides)
    return ScenarioDraft(**base)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"target_resource": "entity_99"}, "unknown_resource"),
        ({"actor_role": "role_99"}, "unknown_role"),
        ({"victim_role": "role_99"}, "unknown_role"),
    ],
)
def test_drops_drafts_with_model_invented_ids(overrides: dict[str, Any], reason: str) -> None:
    artifact = validate_and_prioritize_scenarios(
        package=_sample_package(), drafts=[_draft_with(**overrides)], not_applicable=[]
    )

    assert artifact.scenarios == ()
    assert [d.reason for d in artifact.dropped_scenarios] == [reason]


def test_keeps_extra_action_for_known_resource_and_role_names() -> None:
    artifact = validate_and_prioritize_scenarios(
        package=_sample_package(),
        drafts=[_draft_with(target_resource="Loan", target_action="archive")],
        not_applicable=[],
    )

    assert len(artifact.scenarios) == 1
    assert artifact.scenarios[0].target_resource == "entity_01"


def test_explicit_principle_requires_declared_principle() -> None:
    package = _sample_package()
    package.artifacts["model.json"]["explicit_principles"] = []
    draft = _draft_with(
        source_kind="explicit_principle", principle_ref="principle_01", claim_refs=[]
    )

    artifact = validate_and_prioritize_scenarios(package=package, drafts=[draft], not_applicable=[])

    assert [s.source_kind for s in artifact.scenarios] == ["rule_candidate"]


def test_wrong_category_is_corrected_from_the_sub_check() -> None:
    draft = ScenarioDraft(
        category="A",
        sub_check="idor_read_others",
        title="mismatch",
        claim_refs=["claim_01"],
        block_ids=["B-01-01"],
        actor_role="customer",
        target_resource="entity_01",
        target_action="read",
        expected_behavior="deny",
        required_evidence=RequiredEvidence(evidence_type="body_has_marker", description="m"),
    )

    artifact = validate_and_prioritize_scenarios(
        package=_sample_package(), drafts=[draft], not_applicable=()
    )

    assert artifact.scenarios[0].category == "B"
