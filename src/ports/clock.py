"""``Clock`` port: wall-clock and monotonic time, injected so tests are deterministic."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """Source of time."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC time."""
        ...

    def monotonic(self) -> float:
        """Return a monotonic reading in seconds (for durations only)."""
        ...
