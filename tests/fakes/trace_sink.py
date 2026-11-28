"""Trace sink fakes: one that records events and one that always fails."""

from bast_agent.kernel.trace_events import TraceEvent


class InMemoryTraceSink:
    """Keeps every written event in ``events``."""

    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def write(self, event: TraceEvent) -> None:
        self.events.append(event)


class FailingSink:
    """Sink whose ``write`` always raises (proves a failing sink surfaces its error)."""

    def write(self, event: TraceEvent) -> None:
        msg = "sink is broken"
        raise OSError(msg)
