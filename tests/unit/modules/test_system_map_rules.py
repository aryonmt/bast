"""Stage-6 compatibility rules between business actions and OpenAPI operations."""

import pytest

from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    ApiField,
    ApiOperation,
    EntityLifecycle,
    FieldMapping,
    OperationMapping,
    SystemMap,
    SystemMapDraft,
)
from src.modules.scenario_gen.system_map_validator import (
    BusinessInventory,
    MapIdentity,
    validate_system_map,
)

pytestmark = pytest.mark.unit

_CATALOG = ApiCatalog(
    openapi_hash="sha256:abc",
    operations=(
        ApiOperation(operation_id="login", method="POST", path="/auth/login"),
        ApiOperation(operation_id="get_survey", method="GET", path="/surveys/{id}"),
        ApiOperation(operation_id="get_owner", method="GET", path="/parcels/{id}/owner"),
        ApiOperation(operation_id="create_survey", method="POST", path="/parcels/{id}/surveys"),
        ApiOperation(operation_id="approve_survey", method="POST", path="/surveys/{id}/approve"),
        ApiOperation(
            operation_id="moderate",
            method="POST",
            path="/properties/{id}/moderate",
            request_body_fields=(ApiField(name="decision", required=True),),
        ),
        ApiOperation(operation_id="list_leases", method="GET", path="/leases"),
    ),
)
_INVENTORY = BusinessInventory(
    entities=(("survey", "Survey"), ("parcel", "Parcel"), ("property", "Property")),
    roles=(),
    fields=(("parcel", "owner_info", "Owner info"),),
    operations=(
        ("survey", "read"),
        ("survey", "update"),
        ("survey", "approve"),
        ("property", "review"),
        ("property", "reject"),
    ),
)
_IDENTITY = MapIdentity(run_id="r", document_hash="h", snapshot_id="s")


def _validate(draft: SystemMapDraft) -> SystemMap:
    return validate_system_map(
        identity=_IDENTITY,
        inventory=_INVENTORY,
        catalog=_CATALOG,
        draft=draft,
        accounts=[AccountRef(role="x", username="u")],
    )


def _op(resource: str, action: str, *ids: str) -> OperationMapping:
    return OperationMapping(
        resource_id=resource, action=action, operation_ids=list(ids), status="mapped"
    )


def test_update_cannot_map_to_a_collection_create_operation() -> None:
    result = _validate(
        SystemMapDraft(operation_mappings=[_op("survey", "update", "create_survey")])
    )

    mapping = next(m for m in result.operation_mappings if m.action == "update")
    assert mapping.operation_ids == []
    assert mapping.status == "unmapped"
    assert [r.reason for r in result.rejected_mappings] == ["action_method_mismatch"]


def test_update_may_use_an_action_sub_path_of_the_entity() -> None:
    result = _validate(
        SystemMapDraft(operation_mappings=[_op("survey", "update", "approve_survey")])
    )

    mapping = next(m for m in result.operation_mappings if m.action == "update")
    assert mapping.operation_ids == ["approve_survey"]
    assert not result.rejected_mappings


def test_lifecycle_read_op_outside_the_entity_mappings_is_kept() -> None:
    draft = SystemMapDraft(
        operation_mappings=[_op("survey", "update", "approve_survey")],
        entity_lifecycles=[EntityLifecycle(resource_id="survey", read_op="get_survey")],
    )

    lifecycle = next(x for x in _validate(draft).entity_lifecycles if x.resource_id == "survey")

    assert lifecycle.read_op == "get_survey"


def test_action_named_path_and_read_methods_are_accepted() -> None:
    result = _validate(
        SystemMapDraft(
            operation_mappings=[
                _op("survey", "approve", "approve_survey"),
                _op("survey", "read", "get_survey"),
            ]
        )
    )

    kept = {m.action: m.operation_ids for m in result.operation_mappings}
    assert kept["approve"] == ["approve_survey"]
    assert kept["read"] == ["get_survey"]


def test_read_cannot_map_to_a_post_operation() -> None:
    result = _validate(SystemMapDraft(operation_mappings=[_op("survey", "read", "approve_survey")]))

    assert next(m for m in result.operation_mappings if m.action == "read").operation_ids == []


def test_lifecycle_operations_must_not_belong_to_another_entity() -> None:
    draft = SystemMapDraft(
        operation_mappings=[
            _op("survey", "read", "get_survey"),
            _op("parcel", "read", "get_owner"),
        ],
        entity_lifecycles=[
            EntityLifecycle(resource_id="survey", read_op="get_owner", create_op="get_survey")
        ],
    )

    lifecycle = next(x for x in _validate(draft).entity_lifecycles if x.resource_id == "survey")

    assert lifecycle.read_op == "get_survey"
    assert lifecycle.create_op is None


def test_catalog_operations_without_any_mapping_are_counted() -> None:
    result = _validate(SystemMapDraft(operation_mappings=[_op("survey", "read", "get_survey")]))

    assert result.summary.catalog_operations_unmapped == 5


def test_shared_operation_records_the_discriminating_body_field() -> None:
    result = _validate(
        SystemMapDraft(
            operation_mappings=[
                _op("property", "review", "moderate"),
                _op("property", "reject", "moderate"),
            ]
        )
    )

    shared = [m for m in result.operation_mappings if m.resource_id == "property"]
    assert {m.discriminator_field for m in shared} == {"decision"}


def test_field_can_map_to_a_literal_path_segment_of_a_mapped_operation() -> None:
    draft = SystemMapDraft(
        operation_mappings=[_op("parcel", "read", "get_owner")],
        field_mappings=[
            FieldMapping(
                resource_id="parcel",
                field_id="owner_info",
                api_field="owner",
                field_role="private",
                status="mapped",
            )
        ],
    )

    field = _validate(draft).field_mappings[0]

    assert field.api_field == "owner"
    assert field.status == "mapped"
