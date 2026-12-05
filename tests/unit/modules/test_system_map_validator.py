"""Unit tests for deterministic stage-6 system map validation."""

import pytest

from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    ApiField,
    ApiOperation,
    AuthMapping,
    EntityLifecycle,
    FieldMapping,
    OperationMapping,
    RoleMapping,
    SystemMapDraft,
    SystemMapHints,
)
from src.modules.scenario_gen.system_map_validator import (
    BusinessInventory,
    MapIdentity,
    validate_system_map,
)

pytestmark = pytest.mark.unit


def _sample_catalog() -> ApiCatalog:
    return ApiCatalog(
        openapi_version="3.1.0",
        openapi_hash="sha256:abc",
        title="Sample",
        operations=(
            ApiOperation(
                operation_id="login_post",
                method="POST",
                path="/auth/login",
                request_body_fields=(ApiField(name="username", required=True),),
            ),
            ApiOperation(
                operation_id="create_prop",
                method="POST",
                path="/properties",
                request_body_fields=(ApiField(name="price", schema_type="number", required=True),),
            ),
            ApiOperation(
                operation_id="get_prop",
                method="GET",
                path="/properties/{id}",
                response_schema_untyped=True,
            ),
            ApiOperation(
                operation_id="delete_prop",
                method="DELETE",
                path="/properties/{id}",
                is_destructive=True,
            ),
        ),
    )


def _sample_inventory() -> BusinessInventory:
    return BusinessInventory(
        entities=(("entity_01", "Property"),),
        roles=(("role_01", "Owner"), ("role_02", "Reviewer")),
        fields=(("entity_01", "field_01", "Price"),),
        operations=(("entity_01", "create"), ("entity_01", "delete"), ("entity_01", "approve")),
    )


def test_quarantines_hallucinated_refs_and_preserves_unmapped_items() -> None:
    draft = SystemMapDraft(
        auth=AuthMapping(
            operation_id="login_post",
            username_field="username",
            credential_field="ghost_pw_field",
            status="mapped",
        ),
        operation_mappings=[
            OperationMapping(
                resource_id="entity_01",
                action="create",
                operation_ids=["create_prop", "fake_op"],
                status="mapped",
            ),
            OperationMapping(
                resource_id="entity_01",
                action="delete",
                operation_ids=["delete_prop"],
                status="mapped",
            ),
        ],
        entity_lifecycles=[
            EntityLifecycle(
                resource_id="entity_01",
                create_op="create_prop",
                read_op="fake_read",
                observer_role="nonexistent_role",
            ),
        ],
        field_mappings=[
            FieldMapping(
                resource_id="entity_01",
                field_id="field_01",
                api_field="invented_field",
                field_role="amount",
                status="mapped",
            )
        ],
        role_mappings=[
            RoleMapping(
                role_id="role_01",
                role_name="Owner",
                account_usernames=["owner_ali", "ghost_user"],
                status="mapped",
            ),
        ],
    )
    accounts = (AccountRef(role="owner", username="owner_ali"),)

    result = validate_system_map(
        identity=MapIdentity(run_id="r1", document_hash="sha256:doc", snapshot_id="snap-1"),
        inventory=_sample_inventory(),
        catalog=_sample_catalog(),
        draft=draft,
        accounts=accounts,
    )

    assert result.auth.status == "mapped"
    assert result.auth.username_field == "username"
    assert result.auth.credential_field is None

    ops = {(m.resource_id, m.action): m for m in result.operation_mappings}
    assert ops[("entity_01", "create")].status == "partial"
    assert ops[("entity_01", "create")].operation_ids == ["create_prop"]
    assert "DELETE" in ops[("entity_01", "delete")].notes
    assert ops[("entity_01", "approve")].status == "unmapped"

    assert result.entity_lifecycles[0].observer_role is None
    assert result.field_mappings[0].api_field is None
    assert result.field_mappings[0].status == "unmapped"

    roles = {r.role_id: r for r in result.role_mappings}
    assert roles["role_01"].account_usernames == ["owner_ali"]
    assert roles["role_02"].status == "unmapped"
    assert result.summary.rejected_mappings == 6


def test_hints_override_model_guesses() -> None:
    draft = SystemMapDraft(auth=AuthMapping(operation_id=None, status="unmapped"))
    hints = SystemMapHints(
        auth_operation_id="login_post",
        operation_overrides={"entity_01:create": ("create_prop",)},
        field_overrides={"entity_01:field_01": "listing_price"},
        role_overrides={"role_02": ("reviewer_mina",)},
        observer_roles={"entity_01": "reviewer"},
    )
    accounts = (AccountRef(role="reviewer", username="reviewer_mina"),)

    result = validate_system_map(
        identity=MapIdentity(run_id="r1", document_hash="sha256:doc", snapshot_id="snap-1"),
        inventory=_sample_inventory(),
        catalog=_sample_catalog(),
        draft=draft,
        accounts=accounts,
        hints=hints,
    )

    assert result.auth.operation_id == "login_post"
    assert result.auth.status == "mapped"
    assert result.field_mappings[0].api_field == "listing_price"
    assert result.field_mappings[0].status == "mapped"
    assert result.entity_lifecycles[0].observer_role == "reviewer"
    roles = {r.role_id: r for r in result.role_mappings}
    assert roles["role_02"].account_usernames == ["reviewer_mina"]
    assert roles["role_02"].status == "mapped"
