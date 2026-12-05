"""Unit tests for ``build_timeline``: the per-run view of files, stages and events."""

import json
from pathlib import Path

import pytest

from bast_agent.modules.registry import STAGE_NAMES
from bast_agent.modules.run_timeline import build_timeline

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"


def _write(run_dir: Path, name: str, content: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / name).write_text(content, encoding="utf-8")


def _event(event: str, stage: str | None = None, **data: object) -> str:
    return json.dumps(
        {
            "ts": "2026-11-25T10:15:00Z",
            "run_id": RUN_ID,
            "event": event,
            "stage": stage,
            "data": data,
        }
    )


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    folder = tmp_path / RUN_ID
    _write(
        folder,
        "status.json",
        json.dumps(
            {
                "run_id": RUN_ID,
                "state": "COMPLETED",
                "stage": "s02_extract",
                "started_at": "2026-11-25T10:15:00Z",
                "finished_at": "2026-11-25T10:16:00Z",
                "stage_outcomes": {"s01_ingest": "ok", "s02_extract": "ok"},
                "error_code": None,
            }
        ),
    )
    _write(folder, "blocks.json", json.dumps({"blocks": [1, 2, 3]}))
    _write(folder, "model.json", json.dumps({"entities": []}))
    _write(
        folder,
        "trace.jsonl",
        "\n".join(
            [
                _event("run.started"),
                _event("stage.started", stage="s01_ingest"),
                _event("stage.completed", stage="s01_ingest", artifacts=["blocks.json"]),
                _event("stage.started", stage="s02_extract"),
                _event("stage.completed", stage="s02_extract", artifacts=["model.json"]),
                _event("run.completed", state="COMPLETED"),
            ]
        )
        + "\n",
    )
    return folder


def test_timeline_lists_every_file_in_the_run_folder_with_its_size(run_dir):
    timeline = build_timeline(run_dir)

    names = {f.name for f in timeline.files}
    assert {"status.json", "blocks.json", "model.json", "trace.jsonl"} <= names
    blocks = next(f for f in timeline.files if f.name == "blocks.json")
    assert blocks.size_bytes > 0


def test_timeline_groups_trace_events_under_their_stage(run_dir):
    timeline = build_timeline(run_dir)

    by_stage = {s.name: s for s in timeline.stages}
    assert by_stage["s01_ingest"].outcome == "ok"
    assert by_stage["s01_ingest"].artifacts == ["blocks.json"]
    assert [e.event for e in by_stage["s01_ingest"].events] == [
        "stage.started",
        "stage.completed",
    ]
    assert by_stage["s02_extract"].artifacts == ["model.json"]


def test_timeline_keeps_run_level_events_separate(run_dir):
    timeline = build_timeline(run_dir)

    assert [e.event for e in timeline.run_events] == ["run.started", "run.completed"]


def test_timeline_reports_a_missing_trace_as_empty_not_as_an_error(tmp_path):
    folder = tmp_path / RUN_ID
    _write(folder, "status.json", json.dumps({"run_id": RUN_ID, "state": "RUNNING"}))

    timeline = build_timeline(folder)

    assert [s.name for s in timeline.stages] == list(STAGE_NAMES)
    assert all(s.events == [] and s.outcome is None for s in timeline.stages)
    assert timeline.run_events == []
    assert [f.name for f in timeline.files] == ["status.json"]


def test_timeline_lists_all_ten_registry_stages_even_when_unimplemented(tmp_path):
    folder = tmp_path / RUN_ID
    _write(folder, "status.json", json.dumps({"run_id": RUN_ID, "state": "RUNNING"}))

    timeline = build_timeline(folder)

    names = [s.name for s in timeline.stages]
    assert names == list(STAGE_NAMES)
    assert all(s.outcome is None and s.events == [] for s in timeline.stages)


def test_timeline_marks_stages_with_no_trace_as_not_run_and_keeps_registry_order(run_dir):
    timeline = build_timeline(run_dir)

    by_name = {s.name: s for s in timeline.stages}
    assert [s.name for s in timeline.stages] == list(STAGE_NAMES)
    assert by_name["s01_ingest"].outcome == "ok"
    assert by_name["s03_structural_check"].outcome is None
    assert by_name["s10_report"].outcome is None


def test_timeline_marks_a_truncated_last_trace_line_instead_of_crashing(run_dir):
    trace = run_dir / "trace.jsonl"
    trace.write_text(trace.read_text(encoding="utf-8") + '{"ts": "2026-11', encoding="utf-8")

    timeline = build_timeline(run_dir)

    assert timeline.run_events[-1].event == "run.completed"
    assert timeline.warnings == ["trace.jsonl line 7 is not valid JSON; ignored"]


@pytest.mark.parametrize(
    ("stage", "artifact", "other_artifact"),
    [
        ("s03_structural_check", "analysis_intake.json", "semantic_review.json"),
        ("s04_semantic_judge", "semantic_review.json", "matrix.json"),
        ("s05_matrix", "matrix.json", "structural_report.md"),
    ],
)
def test_timeline_shows_visible_outputs_before_stage_completion(
    tmp_path: Path, stage: str, artifact: str, other_artifact: str
) -> None:
    folder = tmp_path / RUN_ID
    _write(folder, artifact, "{}")
    _write(folder, other_artifact, "{}")
    _write(folder, "trace.jsonl", _event("stage.started", stage=stage) + "\n")

    timeline = build_timeline(folder)
    active = next(view for view in timeline.stages if view.name == stage)
    assert active.outcome is None
    assert active.artifacts == [artifact]
    assert all(not view.artifacts for view in timeline.stages if view.name != stage)

    failure = _event("stage.failed", stage=stage)
    _write(folder, "trace.jsonl", _event("stage.started", stage=stage) + "\n" + failure + "\n")

    failed = next(view for view in build_timeline(folder).stages if view.name == stage)
    assert failed.outcome == "failed"
    assert failed.artifacts == [artifact]


def test_timeline_hides_incomplete_atomic_writes(run_dir: Path) -> None:
    _write(run_dir, ".tmp-file.part", '{"partial":')

    timeline = build_timeline(run_dir)

    assert ".tmp-file.part" not in {file.name for file in timeline.files}
