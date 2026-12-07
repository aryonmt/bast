"""Tests for the rerun tool's target lifecycle: clean start, health wait and refusal cases."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from tools.rerun_s08_s10 import _prepare_target

from src.entrypoints.debug.test_systems import TARGET_SYSTEMS, TargetSystemStartError

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.entrypoints.debug.test_systems import TargetSystem

pytestmark = pytest.mark.unit

SYSTEM = TARGET_SYSTEMS[0]


class _FakeManager:
    def __init__(self, start_error: Exception | None = None) -> None:
        self.started: list[str] = []
        self._start_error = start_error

    def start(self, system_id: str) -> dict[str, str]:
        if self._start_error is not None:
            raise self._start_error
        self.started.append(system_id)
        return {"id": system_id}


def _answers(*values: bool) -> Callable[[TargetSystem], bool]:
    queue = list(values)

    def check(_system: TargetSystem) -> bool:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return check


def _no_sleep(_seconds: float) -> None:
    """Skip the polling pause in tests."""


def _ticking_clock() -> Callable[[], float]:
    now = 0.0

    def clock() -> float:
        nonlocal now
        now += 1.0
        return now

    return clock


def test_reset_refuses_when_target_is_already_running() -> None:
    manager = _FakeManager()

    with pytest.raises(SystemExit, match="already running"):
        _prepare_target(
            SYSTEM, manager=manager, reset=True, is_healthy=_answers(True), sleep=_no_sleep
        )

    assert manager.started == []


def test_reset_starts_a_clean_target_and_waits_until_healthy() -> None:
    manager = _FakeManager()

    _prepare_target(
        SYSTEM,
        manager=manager,
        reset=True,
        is_healthy=_answers(False, False, True),
        sleep=_no_sleep,
    )

    assert manager.started == [SYSTEM.id]


def test_no_reset_requires_a_running_target() -> None:
    manager = _FakeManager()

    with pytest.raises(SystemExit, match="not running"):
        _prepare_target(
            SYSTEM, manager=manager, reset=False, is_healthy=_answers(False), sleep=_no_sleep
        )

    assert manager.started == []


def test_target_that_never_becomes_healthy_is_an_error() -> None:
    with pytest.raises(SystemExit, match="did not become healthy"):
        _prepare_target(
            SYSTEM,
            manager=_FakeManager(),
            reset=True,
            is_healthy=_answers(False),
            sleep=_no_sleep,
            clock=_ticking_clock(),
            wait_seconds=3.0,
        )


def test_failed_start_is_reported_as_a_clear_error() -> None:
    manager = _FakeManager(start_error=TargetSystemStartError())

    with pytest.raises(SystemExit, match="failed to start"):
        _prepare_target(
            SYSTEM, manager=manager, reset=True, is_healthy=_answers(False), sleep=_no_sleep
        )
