"""``TraceSink`` port: destination of trace events; the runner writes, an adapter stores."""

from typing import Protocol

from bast_agent.kernel.trace_events import TraceEvent


class TraceSink(Protocol):
    """Destination of finished trace events."""

    def write(self, event: TraceEvent) -> None:
        """Persist one event."""
        ...
