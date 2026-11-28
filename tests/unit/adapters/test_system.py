"""Unit tests for the system clock and id source."""

import re
from datetime import timedelta

import pytest

from bast_agent.adapters.system import SecureIdSource, SystemClock

pytestmark = pytest.mark.unit


def test_system_clock_is_timezone_aware_utc_and_monotonic_never_goes_back():
    clock = SystemClock()
    assert clock.now().utcoffset() == timedelta(0)
    first = clock.monotonic()
    assert clock.monotonic() >= first


@pytest.mark.parametrize("nbytes", [3, 8, 16])
def test_secure_id_source_returns_lowercase_hex_of_the_right_width(nbytes):
    token = SecureIdSource().token_hex(nbytes)
    assert re.fullmatch(rf"[0-9a-f]{{{2 * nbytes}}}", token)


def test_secure_id_source_does_not_repeat():
    source = SecureIdSource()
    assert len({source.token_hex(16) for _ in range(50)}) == 50
