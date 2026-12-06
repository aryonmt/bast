"""Stage-7 hardening: actor rejection, baseline scope, claim linking, N/A hygiene and coverage."""

from typing import Any

import pytest

from src.domain.analysis_package import AnalysisManifest
from src.domain.scenarios import (
    NotApplicableItem,
    ObjectivesArtifact,
    RequiredEvidence,
    ScenarioDraft,
    SecurityScenario,
)
from src.modules.doc_analysis.analysis_package import AnalysisPackage
from src.modules.scenario_gen.scenario_validator import validate_and_prioritize_scenarios

pytestmark = pytest.mark.unit

_DRAFT_TITLE = "سناریو"
_PARCEL, _SURVEY = "entity_01", "entity_02"
_SURVEYOR, _REVIEWER, _OWNER = "role_01", "role_02", "role_03"


def _roles(*roles: str) -> dict[str, Any]:
    return {"kind": "roles_required", "roles": list(roles), "mode": "any"}


def _fact(name: str, expected: object) -> dict[str, Any]:
    return {"kind": "fact_equals", "fact": name, "expected": expected}


def _claim(
    cid: str, resource: str, action: str, effect: str, *preds: dict[str, Any]
) -> dict[str, Any]:
    return {
        "claim_id": cid,
        "scope": {"resource_id": resource, "action": action},
        "effect": effect,
        "predicates": list(preds),
        "evidence": [{"block_id": "B-01-01"}],
    }


def _package(extra_claims: tuple[dict[str, Any], ...] = ()) -> AnalysisPackage:
    manifest = AnalysisManifest(
        run_id="20261206T100000Z-000001",
        document_hash="sha256:doc",
        snapshot_id="snap-1",
        complete=True,
        files={},
    )
    claims = [
        _claim("c_approve", _SURVEY, "approve", "allow", _roles(_REVIEWER)),
        _claim(
            "c_approve_deny",
            _SURVEY,
            "approve",
            "deny",
            _fact("actor_is_owner", True),
            _roles(_SURVEYOR),
        ),
        _claim(
            "c_owner_pii",
            _PARCEL,
            "read",
            "allow_only",
            {
                "kind": "any_of",
                "alternatives": [
                    {"predicates": [_roles(_OWNER), _fact("actor_is_owner", True)]},
                    {"predicates": [_roles(_REVIEWER)]},
                ],
            },
        ),
        _claim("c_submit", _SURVEY, "submit", "allow", _roles(_SURVEYOR)),
        _claim("c_update", _SURVEY, "update", "allow", _roles(_SURVEYOR)),
        *extra_claims,
    ]
    artifacts: dict[str, dict[str, Any]] = {
        "blocks.json": {"blocks": [{"id": "B-01-01", "text": "متن"}]},
        "model.json": {
            "entities": [
                {"local_id": _PARCEL, "name": "parcel"},
                {"local_id": _SURVEY, "name": "survey"},
            ],
            "business_roles": [
                {"local_id": _SURVEYOR, "name": "surveyor"},
                {"local_id": _REVIEWER, "name": "reviewer"},
                {"local_id": _OWNER, "name": "owner"},
            ],
            "explicit_principles": [],
        },
        "matrix.json": {"claims": claims, "rule_candidates": []},
    }
    return AnalysisPackage(manifest=manifest, artifacts=artifacts)


_SYSTEM_MAP: dict[str, Any] = {
    "operation_mappings": [
        {"resource_id": _SURVEY, "action": "read", "operation_ids": ["get_survey"]},
        {"resource_id": _SURVEY, "action": "approve", "operation_ids": ["approve_survey"]},
        {"resource_id": _SURVEY, "action": "update", "operation_ids": ["create_survey"]},
        {"resource_id": _PARCEL, "action": "read", "operation_ids": ["get_parcel_owner"]},
    ],
    "role_mappings": [
        {"role_id": _SURVEYOR, "role_name": "surveyor", "account_usernames": ["sur_a", "sur_b"]},
        {"role_id": _REVIEWER, "role_name": "reviewer", "account_usernames": ["rev"]},
        {"role_id": _OWNER, "role_name": "owner", "account_usernames": ["own"]},
    ],
}
_CATALOG: dict[str, Any] = {
    "operations": [
        {"operation_id": "get_survey", "method": "GET", "path": "/surveys/{id}"},
        {"operation_id": "approve_survey", "method": "POST", "path": "/surveys/{id}/approve"},
        {"operation_id": "create_survey", "method": "POST", "path": "/parcels/{id}/surveys"},
        {"operation_id": "get_parcel_owner", "method": "GET", "path": "/parcels/{id}/owner"},
    ]
}


def _draft(**overrides: Any) -> ScenarioDraft:
    values: dict[str, Any] = {
        "category": "A",
        "sub_check": "out_of_scope_action",
        "title": _DRAFT_TITLE,
        "source_kind": "matrix_claim",
        "claim_refs": ["c_approve"],
        "block_ids": ["B-01-01"],
        "actor_role": _OWNER,
        "target_resource": _SURVEY,
        "target_action": "approve",
        "expected_behavior": "باید رد شود",
        "required_evidence": RequiredEvidence(evidence_type="state_is", description="تغییر وضعیت"),
    }
    values.update(overrides)
    return ScenarioDraft.model_validate(values)


def _run(drafts: list[ScenarioDraft], **kwargs: Any) -> ObjectivesArtifact:
    package = kwargs.pop("package", None) or _package()
    return validate_and_prioritize_scenarios(
        package=package,
        drafts=drafts,
        not_applicable=kwargs.pop("not_applicable", []),
        system_map=_SYSTEM_MAP,
        api_catalog=kwargs.pop("api_catalog", _CATALOG),
    )


def _proposed(artifact: ObjectivesArtifact) -> list[SecurityScenario]:
    """Scenarios the model proposed, without the ones added for uncovered claims."""
    return [item for item in artifact.scenarios if item.title == _DRAFT_TITLE]


def test_unauthorized_read_actor_in_closed_allow_set_is_dropped() -> None:
    draft = _draft(
        category="E",
        sub_check="confidential_unauthorized_read",
        claim_refs=["c_owner_pii"],
        actor_role=_OWNER,
        target_resource=_PARCEL,
        target_action="read",
        required_evidence=RequiredEvidence(evidence_type="body_has_marker", description="نشت"),
    )

    artifact = _run([draft])

    assert _proposed(artifact) == []
    assert [d.reason for d in artifact.dropped_scenarios] == ["actor_is_authorized_reader"]


def test_peer_attack_keeps_an_allowed_role_as_actor() -> None:
    draft = _draft(
        category="E",
        sub_check="confidential_unauthorized_read",
        claim_refs=["c_owner_pii"],
        actor_role=_OWNER,
        victim_role=_OWNER,
        target_resource=_PARCEL,
        target_action="read",
        required_evidence=RequiredEvidence(evidence_type="body_has_marker", description="نشت"),
    )

    scenario = _proposed(_run([draft]))[0]

    assert scenario.actor_role == _OWNER
    assert scenario.victim_role == _OWNER


def test_role_state_abuse_keeps_the_actor_the_model_chose() -> None:
    draft = _draft(
        category="D",
        sub_check="role_state_abuse",
        claim_refs=["c_approve_deny"],
        actor_role=_REVIEWER,
    )

    assert _run([draft]).scenarios[0].actor_role == _REVIEWER


def test_role_allowed_for_the_action_is_dropped_in_unauthorized_checks() -> None:
    draft = _draft(sub_check="privilege_escalation", actor_role=_REVIEWER)

    artifact = _run([draft])

    assert _proposed(artifact) == []
    assert [d.reason for d in artifact.dropped_scenarios] == ["actor_is_allowed_by_matrix"]


def test_baseline_read_stays_within_the_target_resource() -> None:
    draft = _draft(
        category="B",
        sub_check="idor_modify_others",
        claim_refs=["c_update"],
        actor_role=_SURVEYOR,
        victim_role=_SURVEYOR,
        target_action="update",
        required_evidence=RequiredEvidence(
            evidence_type="field_changed",
            description="تغییر",
            field_path="notes",
            baseline_read_op="get_parcel_owner",
        ),
    )

    evidence = _run([draft]).scenarios[0].required_evidence

    assert evidence.baseline_read_op == "get_survey"


def test_implicit_principle_is_replaced_by_the_matching_matrix_claim() -> None:
    draft = _draft(
        source_kind="implicit_principle",
        principle_ref="separation_of_duties",
        claim_refs=[],
        actor_role=_OWNER,
    )

    [scenario] = _proposed(_run([draft]))

    assert scenario.source_kind == "matrix_claim"
    assert set(scenario.claim_refs) == {"c_approve", "c_approve_deny"}
    assert scenario.principle_ref is None


def test_implicit_limit_scenario_is_not_linked_to_unrelated_claims() -> None:
    draft = _draft(
        category="D",
        sub_check="repeat_sensitive_op",
        source_kind="implicit_principle",
        principle_ref="single_use_enforcement",
        claim_refs=[],
        actor_role=_REVIEWER,
        required_evidence=RequiredEvidence(evidence_type="state_is", description="تکرار"),
    )

    assert _proposed(_run([draft]))[0].source_kind == "implicit_principle"


def test_limit_violation_without_matrix_numeric_limit_is_dropped() -> None:
    draft = _draft(
        category="D",
        sub_check="limit_violation",
        actor_role=_SURVEYOR,
        target_action="update",
        required_evidence=RequiredEvidence(
            evidence_type="counter_gt",
            description="شمارنده",
            field_path="total",
            expected_value="10",
        ),
    )

    artifact = _run([draft])

    assert _proposed(artifact) == []
    assert [d.reason for d in artifact.dropped_scenarios] == ["no_numeric_limit_in_matrix"]


def test_limit_violation_is_kept_when_the_scope_has_a_numeric_claim() -> None:
    numeric = _claim(
        "c_limit",
        _SURVEY,
        "update",
        "require",
        {
            "kind": "quantity_compare",
            "fact": "count",
            "operator": "lte",
            "threshold": {"value": 1, "unit": "count"},
        },
    )
    draft = _draft(
        category="D",
        sub_check="limit_violation",
        actor_role=_SURVEYOR,
        target_action="update",
        required_evidence=RequiredEvidence(evidence_type="counter_gt", description="شمارنده"),
    )

    assert len(_proposed(_run([draft], package=_package((numeric,))))) == 1


def test_not_applicable_is_removed_for_sub_checks_that_have_scenarios() -> None:
    na = [
        NotApplicableItem(category="A", sub_check="out_of_scope_action", reason="نیاز ندارد"),
        NotApplicableItem(category="A", sub_check="admin_by_regular_user", reason="مدیر ندارد"),
    ]

    artifact = _run([_draft()], not_applicable=na)

    assert [n.sub_check for n in artifact.not_applicable] == ["admin_by_regular_user"]


def test_claims_without_any_scenario_are_reported() -> None:
    artifact = _run([_draft()])

    uncovered = {item.claim_id for item in artifact.uncovered_claims}
    assert "c_approve" not in uncovered
    assert "c_owner_pii" in uncovered
    assert not {"c_update", "c_submit"} & uncovered  # plain grants have nothing to attack
    assert artifact.summary.claims_total == 2
    assert artifact.summary.claims_uncovered == len(uncovered)


def test_actor_allowed_by_matrix_is_dropped_without_a_system_map() -> None:
    draft = _draft(sub_check="privilege_escalation", actor_role=_REVIEWER)

    artifact = validate_and_prioritize_scenarios(
        package=_package(), drafts=[draft], not_applicable=[], system_map=None, api_catalog=None
    )

    assert _proposed(artifact) == []
    assert [d.reason for d in artifact.dropped_scenarios] == ["actor_is_allowed_by_matrix"]


def test_unknown_claim_id_is_dropped_and_the_claim_recovered_from_the_block() -> None:
    draft = _draft(claim_refs=["c_approve_denyXXXXXX", "totally-made-up"])

    artifact = _run([draft])

    assert not artifact.dropped_scenarios
    refs = _proposed(artifact)[0].claim_refs
    assert refs
    assert "totally-made-up" not in refs


def test_attacker_that_the_matrix_allows_is_not_kept() -> None:
    draft = _draft(sub_check="privilege_escalation", actor_role=_REVIEWER)
    only_reviewer = _package(
        (_claim("c_only", _SURVEY, "approve", "allow_only", _roles(_REVIEWER)),)
    )

    artifact = _run([draft], package=only_reviewer)

    assert all(item.actor_role != _REVIEWER for item in _proposed(artifact))


def test_state_check_excuse_is_rejected_when_the_matrix_requires_a_state() -> None:
    package = _package(
        (_claim("c_state", _SURVEY, "approve", "require", _fact("state", "submitted")),)
    )
    na = [NotApplicableItem(category="C", sub_check="out_of_order_action", reason="کنترل شده")]

    artifact = _run([_draft()], package=package, not_applicable=na)

    assert artifact.not_applicable == ()
    row = next(c for c in artifact.coverage if c.sub_check == "out_of_order_action")
    assert row.status == "missing"


def test_post_reject_scenario_survives_its_terminal_state_oracle() -> None:
    draft = _draft(
        category="C",
        sub_check="post_reject_cancel_action",
        preconditions=["پرونده در وضعیت rejected است"],
        required_evidence=RequiredEvidence(
            evidence_type="state_is",
            description="وضعیت",
            field_path="status",
            expected_value="rejected",
        ),
    )

    artifact = _run([draft])

    kept = _proposed(artifact)
    assert len(kept) == 1
    assert kept[0].required_evidence.evidence_type == "field_changed"


def _read_draft(**overrides: Any) -> ScenarioDraft:
    values: dict[str, Any] = {
        "category": "B",
        "sub_check": "idor_read_others",
        "actor_role": _REVIEWER,
        "target_resource": _PARCEL,
        "target_action": "read",
        "claim_refs": ["c_open"],
        "required_evidence": RequiredEvidence(evidence_type="body_has_marker", description="نشت"),
    }
    values.update(overrides)
    return _draft(**values)


def test_role_with_an_unconditional_grant_is_not_an_idor_attacker() -> None:
    package = _package((_claim("c_open", _PARCEL, "read", "allow", _roles(_REVIEWER)),))

    artifact = _run([_read_draft()], package=package)

    assert _proposed(artifact) == []
    assert [d.reason for d in artifact.dropped_scenarios] == ["actor_is_allowed_by_matrix"]


def test_role_whose_grant_needs_ownership_can_still_attack_others_records() -> None:
    package = _package(
        (
            _claim(
                "c_open", _PARCEL, "read", "allow", _roles(_REVIEWER), _fact("actor_is_owner", True)
            ),
        )
    )

    assert len(_proposed(_run([_read_draft()], package=package))) == 1


def test_public_resource_is_not_an_idor_target() -> None:
    package = _package(
        (_claim("c_open", _PARCEL, "read", "allow", _fact("response_is_public", True)),)
    )

    artifact = _run([_read_draft(actor_role=_OWNER)], package=package)

    assert [d.reason for d in artifact.dropped_scenarios] == ["resource_is_public"]


def _catalog_with_owner_fields(*names: str) -> dict[str, Any]:
    operations = [dict(op) for op in _CATALOG["operations"]]
    for op in operations:
        if op["operation_id"] == "get_parcel_owner":
            op["response_fields"] = [{"name": name} for name in names]
    return {"operations": operations}


def _marker_draft(field_path: str) -> ScenarioDraft:
    evidence = RequiredEvidence(
        evidence_type="body_has_marker", field_path=field_path, description="نشت"
    )
    return _read_draft(actor_role=_SURVEYOR, required_evidence=evidence)


def test_marker_field_the_operation_never_returns_is_dropped() -> None:
    catalog = _catalog_with_owner_fields("owner_name")

    artifact = _run([_marker_draft("national_id")], api_catalog=catalog)

    assert [d.reason for d in artifact.dropped_scenarios] == ["evidence_field_not_in_response"]


def test_marker_field_the_operation_returns_is_kept() -> None:
    catalog = _catalog_with_owner_fields("owner_name", "national_id")

    assert len(_proposed(_run([_marker_draft("national_id")], api_catalog=catalog))) == 1


def test_marker_field_in_wrapped_list_response_is_kept() -> None:
    catalog = _catalog_with_owner_fields("items", "total")

    assert len(_proposed(_run([_marker_draft("national_id")], api_catalog=catalog))) == 1


def test_field_check_ignores_untyped_operations() -> None:
    assert len(_proposed(_run([_marker_draft("national_id")]))) == 1


def test_descriptive_expected_value_is_not_kept_as_an_oracle() -> None:
    evidence = RequiredEvidence(
        evidence_type="field_changed",
        field_path="amount",
        expected_value="مقدار جدید ارسالی",
        description="تغییر",
    )

    artifact = _run([_draft(required_evidence=evidence)])

    assert _proposed(artifact)[0].required_evidence.expected_value is None


def test_machine_readable_expected_value_is_kept() -> None:
    evidence = RequiredEvidence(
        evidence_type="state_is", field_path="status", expected_value="APPROVED", description="x"
    )

    artifact = _run([_draft(required_evidence=evidence)])

    assert _proposed(artifact)[0].required_evidence.expected_value == "APPROVED"
