"""``Tracer``: builds the trace events of one run and hands them to a ``TraceSink``.

Only the runner uses it. Event data is redacted before it is written, so a secret never
reaches ``trace.jsonl``.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import cast

from pydantic import JsonValue
from pydantic_core import to_jsonable_python

from bast_agent.kernel.redaction import redact
from bast_agent.kernel.trace_events import EventName, TraceEvent
from bast_agent.ports.trace import TraceSink


class Tracer:
    """Emits the trace events of exactly one run.

    Args:
        sink: Destination of the events.
        run_id: Run the events belong to.
        now: Returns the current timezone-aware time.
        redactor: Scrubs secrets from event ``data`` (defaults to pattern redaction).
    """

    def __init__(
        self,
        sink: TraceSink,
        *,
        run_id: str,
        now: Callable[[], datetime],
        redactor: Callable[[object], object] = redact,
    ) -> None:
        """Store the collaborators."""
        self._sink = sink
        self._run_id = run_id
        self._now = now
        self._redactor = redactor

    def emit(
        self,
        event: EventName,
        *,
        stage: str | None = None,
        data: Mapping[str, object] | None = None,
    ) -> TraceEvent:
        """Build one event and write it to the sink.

        Args:
            event: Catalogue name of the event.
            stage: Stage the event belongs to; ``None`` for run-level events.
            data: Event specific facts; redacted before they are stored.

        Returns:
            The event that was written.
        """
        record = TraceEvent(
            ts=self._now(),
            run_id=self._run_id,
            event=event,
            stage=stage,
            data=self._clean(data or {}),
        )
        self._sink.write(record)
        return record

    def _clean(self, data: Mapping[str, object]) -> dict[str, JsonValue]:
        cleaned = self._redactor(to_jsonable_python(dict(data)))
        if not isinstance(cleaned, dict):  # pragma: no cover - redactor contract
            msg = "redactor must return a mapping for a mapping input"
            raise TypeError(msg)
        return cast("dict[str, JsonValue]", cleaned)
