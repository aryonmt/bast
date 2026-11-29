"""Strict Pydantic v2 request and response schemas for the ``/v1`` REST API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from bast_agent.domain.run import RunState, StageOutcome

RunLevel = Literal["smoke", "pr", "qa", "pre_release", "scheduled"]
SeverityThreshold = Literal["low", "medium", "high", "critical"]
GatePolicyMode = Literal["warn", "fail"]
MIN_DISTINCT_ROLES = 2


class _StrictSchema(BaseModel):
    """Base schema rejecting unknown fields."""

    model_config = ConfigDict(extra="forbid")


class TargetInput(_StrictSchema):
    """Target QA/Staging system base URL.

    ``token_env`` names an environment variable that holds the bearer token for the probes. The
    token value itself is never sent in a request.
    """

    base_url: str = Field(min_length=1)
    token_env: str | None = Field(default=None, min_length=1)


class AccountInput(_StrictSchema):
    """Test account descriptor referencing a secret environment variable by name."""

    role: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password_env: str = Field(min_length=1)


class ApiDocsInput(_StrictSchema):
    """OpenAPI/Swagger location for the target system (validated only, never fetched here)."""

    openapi_url: str = Field(min_length=1)


class BuildInput(_StrictSchema):
    """CI build metadata associated with the run."""

    build_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    environment: str = Field(min_length=1)


class DocumentPayload(_StrictSchema):
    """Submitted UTF-8 Markdown business analysis document."""

    doc_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    markdown: str


class GatePolicyInput(_StrictSchema):
    """Gate thresholds stored for downstream adjudication and gate stages."""

    fail_on_severity: SeverityThreshold
    potential_policy: GatePolicyMode
    inconclusive_policy: GatePolicyMode


class CreateRunRequest(_StrictSchema):
    """Request body for ``POST /v1/runs``."""

    target: TargetInput
    accounts: list[AccountInput] = Field(min_length=2)
    api_docs: ApiDocsInput | None = None
    build: BuildInput
    document: DocumentPayload
    run_level: RunLevel
    gate: GatePolicyInput
    hints: dict[str, JsonValue] | None = None
    rules_override: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def _validate_distinct_roles(self) -> "CreateRunRequest":
        roles = [acc.role.strip().lower() for acc in self.accounts]
        if len(set(roles)) < MIN_DISTINCT_ROLES:
            msg = "accounts must contain at least two distinct roles"
            raise ValueError(msg)
        return self


class CreateRunResponse(_StrictSchema):
    """Response body for ``POST /v1/runs`` (HTTP 202)."""

    run_id: str
    state: RunState


class RunTargetInfo(_StrictSchema):
    """Test system the run probes; the base URL never carries credentials."""

    base_url: str


class RunDocumentInfo(_StrictSchema):
    """Identity of the business analysis document a run was started with."""

    doc_id: str
    version: str


class RunBuildInfo(_StrictSchema):
    """CI build metadata a run was started with."""

    build_id: str
    version: str
    environment: str


class RunStatusResponse(_StrictSchema):
    """Response body for ``GET /v1/runs/{run_id}``.

    ``target``, ``document`` and ``build`` echo the inputs of the run and are ``None`` when the
    run folder does not have them.
    """

    run_id: str
    state: RunState
    stage: str | None
    stage_outcomes: dict[str, StageOutcome]
    started_at: datetime
    finished_at: datetime | None
    error_code: str | None
    target: RunTargetInfo | None = None
    document: RunDocumentInfo | None = None
    build: RunBuildInfo | None = None


class CancelRunResponse(_StrictSchema):
    """Response body for ``POST /v1/runs/{run_id}/cancel`` (HTTP 202)."""

    run_id: str
    state: RunState
