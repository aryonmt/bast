"""``TargetHttpClient`` port: safety-gated HTTP client for stage-8 test execution.

Layer: ``ports``. Implementations live in ``adapters`` and enforce allowlist, destructive
operation blocking, request budgets, timeouts, cancellation and secret redaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class TargetHttpRequest:
    """One HTTP request issued against the allowlisted test system."""

    method: str
    path: str
    query: dict[str, str] = field(default_factory=dict)
    json_body: dict[str, Any] | list[Any] | None = None
    bearer_token: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TargetHttpResponse:
    """Outcome of one safety-gated HTTP call (supports JSON and raw text/CSV bodies)."""

    status: int | None = None
    content_type: str = ""
    text: str = ""
    json_data: Any = None
    duration_ms: int = 0
    blocked_reason: str | None = None
    error: str | None = None


class TargetHttpClient(Protocol):
    """Safety-gated HTTP port used by stage-8 session management, discovery and execution."""

    def send(self, request: TargetHttpRequest) -> TargetHttpResponse:
        """Send one request if allowed by safety policy; otherwise return a blocked response."""
        ...

    def stats(self) -> dict[str, int]:
        """Return counters of sent, blocked, errored and remaining budgeted requests."""
        ...

    def close(self) -> None:
        """Release underlying HTTP resources."""
        ...
