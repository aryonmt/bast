"""Unit tests for key rotation and request spacing of Model A (no network, fake clock)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from threading import Barrier

import pytest
from pydantic import BaseModel

from src.adapters.llm import throttled
from src.adapters.llm.throttled import (
    MIN_INTERVAL_SECONDS,
    MIN_KEY_INTERVAL_SECONDS,
    KeyPool,
    ThrottledProvider,
    failure_wait_seconds,
)
from src.ports.llm_provider import (
    LlmModelNotFoundError,
    LlmProvider,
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


def test_key_pool_logs_wait_before_sending_the_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()
    only = _Scripted("key-1", [True, True], clock)
    pool = KeyPool([only], clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    pool.generate_structured(_request())
    pool.generate_structured(replace(_request(), call_ref="run/s04-011"))

    assert clock.sleeps == [MIN_KEY_INTERVAL_SECONDS]
    assert (
        f"purpose=t queue=key_pool wait_ms={round(MIN_KEY_INTERVAL_SECONDS * 1000)} "
        "pool_attempt=1 call_ref=run/s04-011" in caplog.text
    )
    assert "key-1" not in caplog.text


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


def test_throttled_provider_logs_wait_before_calling_its_provider(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()
    inner = _Scripted("key-1", [True, True], clock)
    provider = ThrottledProvider(inner, clock=clock.monotonic, sleep=clock.sleep)

    provider.generate_structured(_request())
    provider.generate_structured(_request())

    assert clock.sleeps == [MIN_INTERVAL_SECONDS]
    assert "purpose=t queue=throttle wait_ms=3000" in caplog.text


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


def test_key_pool_fails_over_to_next_key_and_cools_down_failed_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()
    broken = _Scripted("key-1", [False, True], clock)
    healthy = _Scripted("key-2", [True, True], clock)
    pool = KeyPool([broken, healthy], clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    resp = pool.generate_structured(_request())
    assert resp.model == "key-2"
    assert (broken.calls, healthy.calls) == (1, 1)
    assert "purpose=t pool_attempt=1 unavailable next_pool_attempt=2" in caplog.text
    assert "gateway answered" not in caplog.text

    # Next call should still prefer healthy key-2 while key-1 is on cooldown.
    resp2 = pool.generate_structured(_request())
    assert resp2.model == "key-2"
    assert (broken.calls, healthy.calls) == (1, 2)


def test_distinct_keys_can_start_without_global_spacing() -> None:
    clock = _Clock()
    providers = [_Scripted(f"key-{i}", [True], clock) for i in range(3)]
    keys: list[LlmProvider] = list(providers)
    pool = KeyPool(keys, clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)
    outer = ThrottledProvider(
        pool, clock=clock.monotonic, sleep=clock.sleep, min_interval_seconds=0.0
    )
    for _ in range(3):
        outer.generate_structured(_request())
    assert [provider.calls for provider in providers] == [1, 1, 1]
    assert clock.sleeps == []


def test_three_workers_reach_three_distinct_keys_together() -> None:
    barrier = Barrier(3, timeout=5)

    class BlockingProvider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            barrier.wait()
            return LlmResponse(
                parsed=request.response_schema.model_validate({"value": 1}),
                raw_text="{}",
                model="fake",
                model_version="1",
                duration_ms=0,
            )

    pool = KeyPool([BlockingProvider() for _ in range(3)])
    provider = ThrottledProvider(pool, min_interval_seconds=0.0)
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(provider.generate_structured, _request()) for _ in range(3)]
        assert all(future.result().parsed.value == 1 for future in futures)


def test_server_overload_backs_a_key_off_briefly_without_a_pool_wide_freeze() -> None:
    clock = _Clock()
    keys: list[LlmProvider] = [
        _Scripted(f"key-{i}", [i > 3, True, True], clock) for i in range(1, 7)
    ]
    pool = KeyPool(keys, clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    pool.generate_structured(_request())
    pool.generate_structured(_request())

    assert max(clock.sleeps, default=0.0) < 65.0


class _ModelMissing:
    """Provider double whose model id does not exist: every key would fail the same way."""

    def __init__(self) -> None:
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        msg = "model 'review-x' not found (HTTP 404)"
        raise LlmModelNotFoundError(msg)


def test_model_not_found_is_not_rotated_across_keys() -> None:
    clock = _Clock()
    first, second = _ModelMissing(), _ModelMissing()
    pool = KeyPool([first, second], clock=clock.monotonic, sleep=clock.sleep, utc_day=_day)

    with pytest.raises(LlmModelNotFoundError):
        pool.generate_structured(_request())

    assert first.calls + second.calls == 1
    assert clock.sleeps == []
