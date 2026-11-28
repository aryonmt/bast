"""Unit tests for ``modules.tracer.Tracer``."""

import pytest

from bast_agent.kernel.redaction import REDACTED
from bast_agent.kernel.trace_events import EventName
from bast_agent.modules.tracer import Tracer
from tests.fakes.time_and_ids import FakeClock
from tests.fakes.trace_sink import InMemoryTraceSink

pytestmark = pytest.mark.unit


@pytest.fixture
def tracer(sink: InMemoryTraceSink, clock: FakeClock) -> Tracer:
    return Tracer(sink, run_id="20261125T101500Z-000001", now=clock.now)


def test_each_emit_writes_exactly_one_event_to_the_sink(tracer, sink):
    returned = tracer.emit(EventName.RUN_STARTED, data={"x": 1})
    assert sink.events == [returned]
    assert returned.run_id == "20261125T101500Z-000001"
    assert returned.stage is None


def test_stage_name_is_recorded(tracer, sink):
    tracer.emit(EventName.STAGE_SKIPPED, stage="s02_extract", data={"reason": "later"})
    assert sink.events[0].stage == "s02_extract"
    assert sink.events[0].data == {"reason": "later"}


def test_secrets_in_data_are_redacted_before_the_sink_sees_them(tracer, sink):
    tracer.emit(EventName.RUN_FAILED, data={"authorization": "Bearer abcdefghijkl", "n": 2})
    assert sink.events[0].data == {"authorization": REDACTED, "n": 2}


def test_data_is_copied_not_shared(tracer, sink):
    payload = {"items": [1, 2]}
    tracer.emit(EventName.STAGE_COMPLETED, data=payload)
    payload["items"].append(3)
    assert sink.events[0].data == {"items": [1, 2]}
