"""Trace event record and the catalogue of event names.

Every run appends its events to ``<run folder>/trace.jsonl``: one JSON object per line, UTF-8,
LF line ends. Only the runner writes events; stages report through their return value.

Fields of every line:

``ts``      UTC timestamp, ISO 8601 with milliseconds and ``Z``.
``run_id``  Run the event belongs to.
``event``   A member of ``EventName`` (``run.*`` or ``stage.*``).
``stage``   Stage name such as ``s01_ingest``; ``null`` for run-level events.
``data``    Redacted JSON object with event specific facts (see ``docs/tracing.md``).
"""

import json
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_serializer


class EventName(StrEnum):
    """Catalogue of trace event names; the only legal values of ``TraceEvent.event``."""

    RUN_STARTED = "run.started"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    STAGE_STARTED = "stage.started"
    STAGE_COMPLETED = "stage.completed"
    STAGE_FAILED = "stage.failed"
    STAGE_SKIPPED = "stage.skipped"


class TraceEvent(BaseModel):
    """One immutable trace record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ts: datetime
    run_id: str
    event: EventName
    stage: str | None = None
    data: dict[str, JsonValue] = Field(default_factory=dict)

    @field_serializer("ts")
    def _serialize_ts(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def to_json_line(self) -> str:
        """Serialise to one compact JSON line (no trailing newline).

        Returns:
            The JSON text of this event.
        """
        payload = self.model_dump(mode="json")
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
