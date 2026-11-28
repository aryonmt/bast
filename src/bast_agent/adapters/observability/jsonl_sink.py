"""``JsonlSink``: append-only ``trace.jsonl`` writer.

One event is one UTF-8 line ending in a line feed. The file is opened, appended to and closed
for every event, so no handle can leak and a crash leaves a valid prefix. One run is one
process; two processes must not append to the same file.
"""

from pathlib import Path

from bast_agent.kernel.trace_events import TraceEvent


class JsonlSink:
    """Appends events to a JSON Lines file.

    Args:
        path: Target file; parent folders are created on first write.
    """

    def __init__(self, path: Path) -> None:
        """Remember the file path."""
        self._path = path

    def write(self, event: TraceEvent) -> None:
        """Append ``event`` as one JSON line."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(event.to_json_line() + "\n")
