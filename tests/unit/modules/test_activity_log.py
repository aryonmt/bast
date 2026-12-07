"""Unit tests for live stage ``ActivityLog`` and timeline integration (Console Step 1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from src.modules.activity_log import ACTIVITY_ARTIFACT, ActivityLog
from src.modules.run_timeline import build_timeline
from src.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit
RUN_ID = "20261207T100000Z-abc123"


def test_activity_log_records_redacted_entries_via_stage_context() -> None:
    store = InMemoryRunStore()
    log = ActivityLog(
        store,
        run_id=RUN_ID,
        now=lambda: datetime(2026, 12, 7, 10, 0, tzinfo=UTC),
        redactor=lambda value: value.replace("SECRET", "***") if isinstance(value, str) else value,
    )
    ctx = StageContext(run_id=RUN_ID, store=store, log_activity=log.record)
    ctx.log("s08_agent_loop", "اجرای سناریو با توکن SECRET", level="running", details={"code": 200})
    ctx.log("s08_agent_loop", "اجرا کامل شد", level="done")

    saved = json.loads(store.read_text(RUN_ID, ACTIVITY_ARTIFACT))
    entries = saved["entries"]
    assert len(entries) == 2
    assert entries[0]["stage"] == "s08_agent_loop"
    assert entries[0]["level"] == "running"
    assert "SECRET" not in entries[0]["message"]
    assert "***" in entries[0]["message"]
    assert entries[0]["details"] == {"code": 200}
    assert entries[1]["level"] == "done"


def test_build_timeline_reads_activity_log_entries(tmp_path: Path) -> None:
    run_dir = tmp_path / RUN_ID
    console_dir = run_dir / "console"
    console_dir.mkdir(parents=True)
    (console_dir / "status.json").write_text(
        json.dumps({"state": "RUNNING", "stage": "s02_extract"}),
        encoding="utf-8",
    )
    (console_dir / ACTIVITY_ARTIFACT).write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "ts": "2026-12-07T10:00:00+00:00",
                        "stage": "s01_ingest",
                        "level": "done",
                        "message": "پایان استیج 1",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    timeline = build_timeline(run_dir)
    assert len(timeline.activity) == 1
    assert timeline.activity[0]["stage"] == "s01_ingest"
    assert timeline.activity[0]["level"] == "done"
