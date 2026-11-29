"""Model A access control: several API keys in turn, and spacing of requests against rate limits.

``RotatingProvider`` sends each call to the next key in turn. ``ThrottledProvider`` keeps at
least ``MIN_INTERVAL_SECONDS`` between two requests, and after a failed request waits longer
each time the failures repeat: 2 s, then 3 s, then 4.5 s (each wait is 1.5 times the last).
A success resets that backoff.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from bast_agent.ports.llm_provider import LlmError

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import BaseModel

    from bast_agent.ports.llm_provider import LlmProvider, LlmRequest, LlmResponse

MIN_INTERVAL_SECONDS = 2.0
FAILURE_BASE_SECONDS = 2.0
FAILURE_FACTOR = 1.5
MAX_FAILURE_WAIT_SECONDS = 60.0


def failure_wait_seconds(consecutive_failures: int) -> float:
    """Wait after the n-th failure in a row: 2 s, 3 s, 4.5 s, ..., capped at 60 s."""
    wait = FAILURE_BASE_SECONDS * FAILURE_FACTOR ** (consecutive_failures - 1)
    return min(wait, MAX_FAILURE_WAIT_SECONDS)


class RotatingProvider:
    """Sends each call to the next provider in turn (one provider per API key)."""

    def __init__(self, providers: list[LlmProvider]) -> None:
        """Keep the providers in order; at least one is required."""
        if not providers:
            msg = "RotatingProvider needs at least one provider"
            raise ValueError(msg)
        self._providers = list(providers)
        self._next = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Answer with the next provider in turn."""
        provider = self._providers[self._next % len(self._providers)]
        self._next += 1
        return provider.generate_structured(request)


class ThrottledProvider:
    """Spaces the requests of one provider and backs off after failures."""

    def __init__(
        self,
        inner: LlmProvider,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Wrap ``inner``; ``clock`` and ``sleep`` are injectable for tests."""
        self._inner = inner
        self._clock = clock
        self._sleep = sleep
        self._not_before = 0.0
        self._failures = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Wait until the next request is allowed, then call the inner provider."""
        wait = self._not_before - self._clock()
        if wait > 0:
            self._sleep(wait)
        started = self._clock()
        succeeded = False
        try:
            response = self._inner.generate_structured(request)
            succeeded = True
        except LlmError:
            self._failures += 1
            raise
        finally:
            # Every exit path (also unexpected exceptions) keeps the minimum spacing.
            if succeeded:
                self._failures = 0
            wait = 0.0 if succeeded or self._failures == 0 else failure_wait_seconds(self._failures)
            self._not_before = max(started + MIN_INTERVAL_SECONDS, self._clock() + wait)
        return response
