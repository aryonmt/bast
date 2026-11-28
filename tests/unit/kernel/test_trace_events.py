"""Unit tests for the ``TraceEvent`` record."""

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from bast_agent.kernel.trace_events import EventName, TraceEvent

pytestmark = pytest.mark.unit

TS = datetime(2026, 11, 25, 10, 15, 0, 123000, tzinfo=UTC)


def make(**overrides: object) -> TraceEvent:
    fields: dict[str, object] = {
        "ts": TS,
        "run_id": "20261125T101500Z-000001",
        "event": EventName.STAGE_STARTED,
        "stage": "s01_ingest",
        "data": {"n": 1},
    }
    fields.update(overrides)
    return TraceEvent(**fields)  # type: ignore[arg-type]


def test_line_is_one_compact_json_object_with_utc_milliseconds():
    line = make().to_json_line()
    assert "\n" not in line
    assert json.loads(line) == {
        "ts": "2026-11-25T10:15:00.123Z",
        "run_id": "20261125T101500Z-000001",
        "event": "stage.started",
        "stage": "s01_ingest",
        "data": {"n": 1},
    }


def test_other_timezones_are_written_in_utc():
    local = datetime(
        2026, 11, 25, 13, 45, 0, 123000, tzinfo=timezone(timedelta(hours=3, minutes=30))
    )
    assert json.loads(make(ts=local).to_json_line())["ts"] == "2026-11-25T10:15:00.123Z"


def test_non_ascii_text_is_kept_as_is():
    assert "سلام" in make(data={"text": "سلام"}).to_json_line()


def test_unknown_event_name_is_rejected():
    with pytest.raises(ValidationError):
        make(event="made.up")


def test_extra_fields_are_rejected():
    with pytest.raises(ValidationError):
        make(seq=1)
