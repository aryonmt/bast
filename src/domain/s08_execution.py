"""Domain contracts for stage 8 (``s08_agent_loop``): sessions, world state and results."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionStatus = Literal[
    "executed",
    "blocked_by_safety",
    "setup_failed",
    "skipped",
    "error",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HttpExchange(_Frozen):
    """Sanitized record of one HTTP request and response (never holds secrets or tokens)."""

    method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    query: dict[str, str] = Field(default_factory=dict)
    request_body_preview: str = ""
    account: str | None = None
    status: int | None = None
    content_type: str = ""
    body_preview: str = ""
    blocked_by_safety: str | None = None
    error: str | None = None
    duration_ms: int = 0


class SessionRecord(_Frozen):
    """Authentication status of one test account; never contains passwords or bearer tokens."""

    username: str = Field(min_length=1)
    role_id: str = ""
    role_name: str = ""
    authenticated: bool = False
    status_code: int | None = None
    error: str | None = None
    profile: dict[str, Any] = Field(default_factory=dict)


class DiscoveredRecord(_Frozen):
    """One seeded or created record discovered via read-only GET during stage-8 discovery."""

    operation_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    account: str = ""
    record_id: str = Field(min_length=1)
    owner: str | None = None
    state: str | None = None
    summary_fields: dict[str, Any] = Field(default_factory=dict)


class WorldStateSnapshot(_Frozen):
    """Compact summary of real records discovered before scenario execution."""

    endpoints_probed: int = 0
    records_total: int = 0
    records: list[DiscoveredRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ScenarioExecutionResult(_Frozen):
    """Evidence bundle produced for one executed security test scenario."""

    scenario_id: str = Field(min_length=1)
    status: ExecutionStatus
    actor_account: str | None = None
    victim_account: str | None = None
    exchanges: list[HttpExchange] = Field(default_factory=list)
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    notes: str = ""


class ExecutionResults(_Frozen):
    """Top-level ``execution_results.json`` artifact written by stage 8."""

    schema_version: str = "1.0"
    run_id: str = Field(min_length=1)
    document_hash: str = ""
    snapshot_id: str = ""
    step: str = "step1_discovery"
    sessions: list[SessionRecord] = Field(default_factory=list)
    world_state: WorldStateSnapshot = Field(default_factory=WorldStateSnapshot)
    scenarios: list[ScenarioExecutionResult] = Field(default_factory=list)
    safety_stats: dict[str, int] = Field(default_factory=dict)
    skipped: str | None = None
