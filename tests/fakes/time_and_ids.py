"""Deterministic ``Clock`` and ``IdSource`` fakes."""

from datetime import UTC, datetime, timedelta

START = datetime(2026, 11, 25, 10, 15, 0, tzinfo=UTC)


class FakeClock:
    """Clock that advances by a fixed step on every reading (no real time involved).

    Args:
        start: First value returned by ``now``.
        tick: Wall-clock advance per ``now`` call.
        mono_tick: Monotonic advance per ``monotonic`` call, in seconds.
    """

    def __init__(
        self,
        start: datetime = START,
        tick: timedelta = timedelta(milliseconds=10),
        mono_tick: float = 0.005,
    ) -> None:
        self._now = start
        self._tick = tick
        self._mono = 100.0
        self._mono_tick = mono_tick

    def now(self) -> datetime:
        current = self._now
        self._now += self._tick
        return current

    def monotonic(self) -> float:
        current = self._mono
        self._mono += self._mono_tick
        return current


class FakeIdSource:
    """Id source returning 1, 2, 3, ... as zero-padded hex of the requested width."""

    def __init__(self) -> None:
        self._counter = 0

    def token_hex(self, nbytes: int) -> str:
        self._counter += 1
        return f"{self._counter:0{2 * nbytes}x}"
