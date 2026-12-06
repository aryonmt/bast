"""Domain contracts for stage 6: OpenAPI catalog and validated system map.

LLM-facing draft models use ``list[...]`` fields so Gemini's ``responseJsonSchema`` receives
standard JSON Schema arrays and ``adapters/llm/answers.py`` can salvage valid items if a
single entry fails validation.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
ParamLocation = Literal["path", "query", "header", "cookie"]
MappingStatus = Literal["mapped", "partial", "unmapped"]
RoleMappingStatus = Literal["mapped", "unmapped", "ambiguous"]
FieldRole = Literal["id", "owner", "state", "amount", "counter", "private", "other"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AccountRef(_Frozen):
    """Reference to a test account; carries only env var name, never a secret."""

    role: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password_env: str = ""
    purpose: str = ""


class SystemMapHints(_Frozen):
    """Optional user-provided mapping overrides that take precedence over model guesses."""

    auth_operation_id: str | None = None
    operation_overrides: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    observer_roles: dict[str, str] = Field(default_factory=dict)
    field_overrides: dict[str, str] = Field(default_factory=dict)
    role_overrides: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class ApiParam(_Frozen):
    """One non-body parameter extracted from an OpenAPI operation."""

    name: str = Field(min_length=1)
    location: ParamLocation
    required: bool = False
    schema_type: str = "string"


class ApiField(_Frozen):
    """One request or response JSON property extracted from an OpenAPI schema."""

    name: str = Field(min_length=1)
    schema_type: str = "any"
    required: bool = False


class ApiOperation(_Frozen):
    """Compact, security-relevant summary of one OpenAPI operation."""

    operation_id: str = Field(min_length=1)
    method: HttpMethod
    path: str = Field(min_length=1)
    tags: tuple[str, ...] = ()
    summary: str = ""
    description: str = ""
    path_params: tuple[ApiParam, ...] = ()
    query_params: tuple[ApiParam, ...] = ()
    request_body_fields: tuple[ApiField, ...] = ()
    response_fields: tuple[ApiField, ...] = ()
    response_schema_untyped: bool = False
    is_destructive: bool = False
    requires_auth: bool = False


class ApiCatalog(_Frozen):
    """Deterministic catalog of operations parsed from a validated OpenAPI document."""

    schema_version: str = "1.0"
    openapi_version: str = ""
    openapi_hash: str = Field(min_length=1)
    title: str = ""
    operations: tuple[ApiOperation, ...] = ()


class AuthMapping(_Frozen):
    """How test accounts authenticate against the target API."""

    operation_id: str | None = None
    username_field: str | None = None
    credential_field: str | None = None
    auth_response_field: str | None = None
    status: MappingStatus = "unmapped"
    notes: str = ""


class OperationMapping(_Frozen):
    """Link between one business ``(resource_id, action)`` and OpenAPI operation(s)."""

    resource_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    operation_ids: list[str] = Field(default_factory=list)
    status: MappingStatus = "unmapped"
    notes: str = ""
    discriminator_field: str | None = None


class EntityLifecycle(_Frozen):
    """Create, read, list/search operations and observer role for one business entity."""

    resource_id: str = Field(min_length=1)
    create_op: str | None = None
    read_op: str | None = None
    list_search_ops: list[str] = Field(default_factory=list)
    observer_role: str | None = None
    notes: str = ""


class FieldMapping(_Frozen):
    """Link between a business field and an API field plus its security role."""

    resource_id: str = Field(min_length=1)
    field_id: str = Field(min_length=1)
    api_field: str | None = None
    field_role: FieldRole = "other"
    status: MappingStatus = "unmapped"
    notes: str = ""


class RoleMapping(_Frozen):
    """Link between a business role from the document and available test accounts."""

    role_id: str = Field(min_length=1)
    role_name: str = Field(min_length=1)
    account_usernames: list[str] = Field(default_factory=list)
    status: RoleMappingStatus = "unmapped"
    notes: str = ""


class RejectedMapping(_Frozen):
    """Record of an invalid model reference rejected by deterministic validation."""

    section: str = Field(min_length=1)
    target: str = Field(min_length=1)
    invalid_ref: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class SystemMapDraft(_Frozen):
    """Structured LLM output schema for stage 6 before deterministic validation."""

    auth: AuthMapping = Field(default_factory=AuthMapping)
    operation_mappings: list[OperationMapping] = Field(default_factory=list)
    entity_lifecycles: list[EntityLifecycle] = Field(default_factory=list)
    field_mappings: list[FieldMapping] = Field(default_factory=list)
    role_mappings: list[RoleMapping] = Field(default_factory=list)


class SystemMapSummary(_Frozen):
    """Counts summarizing mapping coverage across operations, fields and roles."""

    operations_mapped: int = 0
    operations_partial: int = 0
    operations_unmapped: int = 0
    catalog_operations_unmapped: int = 0
    fields_mapped: int = 0
    fields_unmapped: int = 0
    roles_mapped: int = 0
    roles_unmapped: int = 0
    roles_ambiguous: int = 0
    rejected_mappings: int = 0


class SystemMap(_Frozen):
    """Validated stage-6 artifact linking the stage-5 business model to OpenAPI."""

    schema_version: str = "1.0"
    run_id: str = Field(min_length=1)
    document_hash: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    openapi_hash: str = Field(min_length=1)
    catalog_operation_count: int = Field(ge=0)
    auth: AuthMapping = Field(default_factory=AuthMapping)
    operation_mappings: tuple[OperationMapping, ...] = ()
    entity_lifecycles: tuple[EntityLifecycle, ...] = ()
    field_mappings: tuple[FieldMapping, ...] = ()
    role_mappings: tuple[RoleMapping, ...] = ()
    rejected_mappings: tuple[RejectedMapping, ...] = ()
    summary: SystemMapSummary = Field(default_factory=SystemMapSummary)
