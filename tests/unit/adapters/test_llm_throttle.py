"""Unit tests for key rotation and request spacing of Model A (no network, fake clock)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm import throttled
from bast_agent.adapters.llm.throttled import (
    MIN_INTERVAL_SECONDS,
    MIN_KEY_INTERVAL_SECONDS,
    KeyPool,
    ThrottledProvider,
    failure_wait_seconds,
)
from bast_agent.ports.llm_provider import (
    LlmRequest,
    LlmResponse,
    LlmUnavailableError,
)

pytestmark = pytest.mark.unit


class _Answer(BaseModel):
    value: int


class _Clock:
    """Fake monotonic clock; ``sleep`` advances it instead of waiting."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class _Scripted:
    """Provider double answering from a script: ``True`` succeeds, ``False`` fails."""

    def __init__(self, name: str, script: list[bool], clock: _Clock, cost: float = 0.0) -> None:
        self.name = name
        self.script = list(script)
        self.clock = clock
        self.cost = cost
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        self.clock.now += self.cost
        if self.script.pop(0):
            return LlmResponse(
                parsed=request.response_schema.model_validate({"value": 1}),
                raw_text="{}",
                model=self.name,
                model_version=self.name,
                duration_ms=0,
            )
        msg = "gateway answered HTTP 503"
        raise LlmUnavailableError(msg)


def _request() -> LlmRequest[_Answer]:
    return LlmRequest(
        system_prompt="s", user_prompt="u", response_schema=_Answer, temperature=0.0, purpose="t"
    )


def test_keys_are_used_alternately() -> None:
    clock = _Clock()
    first = _Scripted("key-1", [True] * 4, clock)
    second = _Scripted("key-2", [True] * 4, clock)
    pool = KeyPool([first, second], clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    for _ in range(4):
        pool.generate_structured(_request())

    assert (first.calls, second.calls) == (2, 2)


def _day() -> date:
    return date(2026, 11, 30)


def test_one_key_waits_four_seconds_between_its_requests() -> None:
    clock = _Clock()
    only = _Scripted("key-1", [True, True], clock)
    pool = KeyPool([only], clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    pool.generate_structured(_request())
    pool.generate_structured(_request())

    assert clock.sleeps == [MIN_KEY_INTERVAL_SECONDS]


def test_daily_limit_per_key_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(throttled, "DAILY_REQUEST_LIMIT", 2)
    clock = _Clock()
    pool = KeyPool(
        [_Scripted("key-1", [True] * 3, clock)],
        clock=clock.monotonic,
        sleep=clock.sleep,
        utc_day=_day,
    )
    pool.generate_structured(_request())
    pool.generate_structured(_request())
    with pytest.raises(LlmUnavailableError, match="daily request limit"):
        pool.generate_structured(_request())


def test_token_window_makes_a_key_wait_for_a_free_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(throttled, "TOKENS_PER_MINUTE_LIMIT", 5_000)
    clock = _Clock()
    pool = KeyPool(
        [_Scripted("key-1", [True] * 3, clock)],
        clock=clock.monotonic,
        sleep=clock.sleep,
        utc_day=_day,
    )
    for _ in range(3):
        pool.generate_structured(_request())

    # Two requests fit in one minute's token budget; the third must wait for the first to expire.
    assert clock.now >= 60.0


def test_requests_are_at_least_two_seconds_apart() -> None:
    clock = _Clock()
    inner = _Scripted("key-1", [True, True], clock)
    provider = ThrottledProvider(inner, clock=clock.monotonic, sleep=clock.sleep)

    provider.generate_structured(_request())
    provider.generate_structured(_request())

    assert clock.sleeps == [MIN_INTERVAL_SECONDS]


def test_a_slow_answer_counts_toward_the_spacing() -> None:
    clock = _Clock()
    inner = _Scripted("key-1", [True, True], clock, cost=3.0)
    provider = ThrottledProvider(inner, clock=clock.monotonic, sleep=clock.sleep)

    provider.generate_structured(_request())
    provider.generate_structured(_request())

    assert clock.sleeps == []


def test_failures_wait_two_then_three_then_four_and_a_half_seconds() -> None:
    assert [failure_wait_seconds(n) for n in (1, 2, 3)] == [2.0, 3.0, 4.5]

    clock = _Clock()
    inner = _Scripted("key-1", [False, False, False, True], clock)
    provider = ThrottledProvider(inner, clock=clock.monotonic, sleep=clock.sleep)
    for _ in range(3):
        with pytest.raises(LlmUnavailableError):
            provider.generate_structured(_request())
    provider.generate_structured(_request())

    assert clock.sleeps == [max(2.0, MIN_INTERVAL_SECONDS), 3.0, 4.5]


def test_a_success_resets_the_failure_backoff() -> None:
    clock = _Clock()
    inner = _Scripted("key-1", [False, True, False, True], clock)
    provider = ThrottledProvider(inner, clock=clock.monotonic, sleep=clock.sleep)
    with pytest.raises(LlmUnavailableError):
        provider.generate_structured(_request())
    provider.generate_structured(_request())
    with pytest.raises(LlmUnavailableError):
        provider.generate_structured(_request())
    provider.generate_structured(_request())

    assert clock.sleeps == [MIN_INTERVAL_SECONDS] * 3


def test_failure_wait_is_capped() -> None:
    assert failure_wait_seconds(50) == 60.0
