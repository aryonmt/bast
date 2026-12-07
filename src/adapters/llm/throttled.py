"""Model A access control: several API keys in turn, and spacing of requests against rate limits.

``RotatingProvider`` sends each call to the next key in turn. ``ThrottledProvider`` keeps at
least ``MIN_INTERVAL_SECONDS`` between two requests, and after a failed request waits longer
each time the failures repeat: 2 s, then 3 s, then 4.5 s (each wait is 1.5 times the last).
A success resets that backoff.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from src.ports.llm_provider import LlmError, LlmModelNotFoundError, LlmUnavailableError

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import BaseModel

    from src.ports.llm_provider import LlmProvider, LlmRequest, LlmResponse

MIN_INTERVAL_SECONDS = 3.0
logger = logging.getLogger(__name__)
_MIN_LOGGED_WAIT_SECONDS = 1.0
FAILURE_BASE_SECONDS = 2.0
FAILURE_FACTOR = 1.5
MAX_FAILURE_WAIT_SECONDS = 60.0


def failure_wait_seconds(consecutive_failures: int) -> float:
    """Wait after the n-th failure in a row: 2 s, 3 s, 4.5 s, ..., capped at 60 s."""
    wait = FAILURE_BASE_SECONDS * FAILURE_FACTOR ** (consecutive_failures - 1)
    return min(wait, MAX_FAILURE_WAIT_SECONDS)


MIN_KEY_INTERVAL_SECONDS = 12.5  # <= 4.8 RPM/key (safe even for 5 RPM or 3 keys/project)
KEY_COOLDOWN_SECONDS = 65.0  # full minute + skew margin cooldown after 429/unavailable
MAX_KEY_FAILOVERS = 14  # cover full key pool plus post-cooldown recovery
_SINGLE_KEY_COUNT = 1
_COOLDOWN_RECOVERY_ATTEMPTS = 3
_MAX_TIMEOUT_ATTEMPTS = 2
SERVER_ERROR_BACKOFF_SECONDS = 15.0  # a 5xx is Gemini overload, not this key's quota
MAX_SERVER_ERROR_BACKOFF_SECONDS = 60.0
_SERVER_ERROR = re.compile(r"HTTP 5\d\d")
_POOL_STORM_THRESHOLD = 3
_POOL_SEVERE_STORM_THRESHOLD = 6
_POOL_COOLDOWN_SECONDS = 25.0
_POOL_SEVERE_COOLDOWN_SECONDS = 65.0
DAILY_REQUEST_LIMIT = 500  # requests per key per UTC day
TOKENS_PER_MINUTE_LIMIT = 250_000  # per key
TOKEN_BUDGET_FRACTION = 0.70  # 30% safety margin under per-minute TPM limit
OUTPUT_TOKEN_ALLOWANCE = 6_144  # accounts for thinking + structured JSON tokens
CHARS_PER_TOKEN = 2.0  # conservative for Persian text
_MINUTE = 62.0  # 60s window + 2s clock-skew margin


def estimate_tokens(request: LlmRequest[Any]) -> int:
    """Upper estimate of the tokens one request uses: its prompts plus the answer allowance."""
    chars = len(request.system_prompt) + len(request.user_prompt)
    return int(chars / CHARS_PER_TOKEN) + OUTPUT_TOKEN_ALLOWANCE


@dataclass
class _KeyState:
    provider: LlmProvider
    next_start: float = 0.0
    day: date | None = None
    day_count: int = 0
    token_log: deque[tuple[float, int]] = field(default_factory=deque)


def _log_queue_wait(request: LlmRequest[Any], wait: float, attempt: int) -> None:
    if wait >= _MIN_LOGGED_WAIT_SECONDS:
        logger.warning(
            "LLM purpose=%s queue=key_pool wait_ms=%d pool_attempt=%d call_ref=%s",
            request.purpose,
            round(wait * 1000),
            attempt,
            request.call_ref,
        )


class KeyPool:
    """Sends each call to one of several API keys, honouring each key's own limits.

    Per key: at least ``MIN_KEY_INTERVAL_SECONDS`` between requests (15 per minute), at most
    ``DAILY_REQUEST_LIMIT`` requests per UTC day, and at most ``TOKENS_PER_MINUTE_LIMIT`` (with a
    margin) estimated tokens in any minute. Among keys that can go now, the pool takes the one that
    is free soonest, with ties going to the key after the one used last, so keys still alternate.
    """

    def __init__(
        self,
        providers: list[LlmProvider],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        utc_day: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        """Keep one state per key; at least one key is required."""
        if not providers:
            msg = "KeyPool needs at least one key"
            raise ValueError(msg)
        self._keys = [_KeyState(provider=provider) for provider in providers]
        self._clock = clock
        self._sleep = sleep
        self._utc_day = utc_day
        self._last = len(self._keys) - 1
        self._lock = threading.Lock()
        self._pool_cooldown_until = 0.0
        self._consecutive_429 = 0
        self._consecutive_5xx = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Reserve a start on the best key, wait for it, and fail over on unavailability."""
        tokens = estimate_tokens(request)
        attempts = self._attempt_limit()
        last_error: LlmUnavailableError | None = None
        timeout_failures = 0
        for attempt in range(1, attempts + 1):
            with self._lock:
                key, start = self._reserve(tokens)
            wait = start - self._clock()
            _log_queue_wait(request, wait, attempt)
            if wait > 0:
                self._sleep(wait)
            self._wait_pool_cooldown()
            try:
                response = key.provider.generate_structured(request)
            except LlmModelNotFoundError:
                # The model id is wrong for every key, so rotating only wastes calls and time.
                raise
            except LlmUnavailableError as exc:
                last_error = exc
                self._record_unavailable(key, exc)
                if _is_timeout_error(exc):
                    timeout_failures += 1
                    if timeout_failures >= _MAX_TIMEOUT_ATTEMPTS:
                        break
                if attempt < attempts:
                    logger.warning(
                        "LLM purpose=%s pool_attempt=%d unavailable "
                        "next_pool_attempt=%d call_ref=%s",
                        request.purpose,
                        attempt,
                        attempt + 1,
                        request.call_ref,
                    )
            else:
                with self._lock:
                    self._consecutive_429 = 0
                    self._consecutive_5xx = 0
                    key.next_start = max(key.next_start, self._clock() + MIN_KEY_INTERVAL_SECONDS)
                return response
        if last_error is not None:
            raise last_error
        msg = "KeyPool must allow at least one request attempt"
        raise RuntimeError(msg)

    def _attempt_limit(self) -> int:
        key_count = len(self._keys)
        if key_count == _SINGLE_KEY_COUNT:
            return _SINGLE_KEY_COUNT
        return min(key_count + _COOLDOWN_RECOVERY_ATTEMPTS, MAX_KEY_FAILOVERS)

    def _record_unavailable(self, key: _KeyState, exc: LlmUnavailableError) -> None:
        with self._lock:
            now = self._clock()
            if _is_daily_quota_error(exc):
                key.day_count = DAILY_REQUEST_LIMIT
                return
            if _SERVER_ERROR.search(str(exc)):
                self._consecutive_5xx += 1
                backoff = SERVER_ERROR_BACKOFF_SECONDS * 2 ** (self._consecutive_5xx - 1)
                key.next_start = max(
                    key.next_start, now + min(backoff, MAX_SERVER_ERROR_BACKOFF_SECONDS)
                )
                return
            key.next_start = max(key.next_start, now + KEY_COOLDOWN_SECONDS)
            if _is_timeout_error(exc):
                return
            self._consecutive_429 += 1
            if self._consecutive_429 >= _POOL_SEVERE_STORM_THRESHOLD:
                self._pool_cooldown_until = max(
                    self._pool_cooldown_until, now + _POOL_SEVERE_COOLDOWN_SECONDS
                )
            elif self._consecutive_429 >= _POOL_STORM_THRESHOLD:
                self._pool_cooldown_until = max(
                    self._pool_cooldown_until, now + _POOL_COOLDOWN_SECONDS
                )

    def _reserve(self, tokens: int) -> tuple[_KeyState, float]:
        today = self._utc_day()
        now = self._clock()
        best: tuple[float, int, _KeyState] | None = None
        for offset in range(1, len(self._keys) + 1):
            index = (self._last + offset) % len(self._keys)
            key = self._keys[index]
            if key.day != today:
                key.day, key.day_count = today, 0
            if key.day_count >= DAILY_REQUEST_LIMIT:
                continue
            start = self._earliest_start(key, now, tokens)
            if best is None or start < best[0]:
                best = (start, index, key)
        if best is None:
            msg = "every Gemini key has reached its daily request limit"
            raise LlmUnavailableError(msg)
        start, index, key = best
        self._last = index
        key.next_start = start + MIN_KEY_INTERVAL_SECONDS
        key.day_count += 1
        key.token_log.append((start, tokens))
        return key, start

    def _wait_pool_cooldown(self) -> None:
        while True:
            with self._lock:
                extra = self._pool_cooldown_until - self._clock()
            if extra <= 0:
                return
            self._sleep(extra)

    def _earliest_start(self, key: _KeyState, now: float, tokens: int) -> float:
        start = max(now, key.next_start, self._pool_cooldown_until)
        budget = TOKENS_PER_MINUTE_LIMIT * TOKEN_BUDGET_FRACTION
        if tokens > budget:
            logger.warning(
                "LLM request estimated %d tokens exceeds per-minute budget %.0f", tokens, budget
            )
        while key.token_log and key.token_log[0][0] <= start - _MINUTE:
            key.token_log.popleft()
        used = sum(amount for when, amount in key.token_log if when > start - _MINUTE)
        if used + tokens <= budget:
            return start
        # Wait until enough of the minute's tokens have left the window.
        remaining = used
        for when, amount in key.token_log:
            if when <= start - _MINUTE:
                continue
            remaining -= amount
            start = max(start, when + _MINUTE)
            if remaining + tokens <= budget:
                break
        return start


class ThrottledProvider:
    """Spaces the requests of one provider and backs off after failures; safe across threads.

    Each request reserves its start time under a lock. The next reservation is at least
    ``MIN_INTERVAL_SECONDS`` after this start; after a failure it is at least the failure wait
    after the failure. Requests sent from several threads therefore start one after another, with
    the spacing kept, and the waiting happens outside the lock.
    """

    def __init__(
        self,
        inner: LlmProvider,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        min_interval_seconds: float = MIN_INTERVAL_SECONDS,
    ) -> None:
        """Wrap ``inner``; ``clock`` and ``sleep`` are injectable for tests."""
        self._inner = inner
        self._clock = clock
        self._sleep = sleep
        self._min_interval_seconds = min_interval_seconds
        self._lock = threading.Lock()
        self._next_start = 0.0
        self._failures = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Reserve the next start, wait for it, then call the inner provider."""
        with self._lock:
            start = max(self._clock(), self._next_start)
            self._next_start = start + self._min_interval_seconds
        wait = start - self._clock()
        if wait >= _MIN_LOGGED_WAIT_SECONDS:
            logger.warning(
                "LLM purpose=%s queue=throttle wait_ms=%d call_ref=%s",
                request.purpose,
                round(wait * 1000),
                request.call_ref,
            )
        if wait > 0:
            self._sleep(wait)
        try:
            response = self._inner.generate_structured(request)
        except LlmError:
            with self._lock:
                self._failures += 1
                failures = self._failures
                self._next_start = max(
                    self._next_start, self._clock() + failure_wait_seconds(failures)
                )
            raise
        with self._lock:
            self._failures = 0
        return response


def _is_daily_quota_error(exc: LlmUnavailableError) -> bool:
    text = str(exc)
    return "quota=rpd" in text or ",rpd" in text


def _is_timeout_error(exc: LlmUnavailableError) -> bool:
    return "Timeout" in str(exc)
