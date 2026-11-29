"""Read-only view of one run folder: its files, its stages and its trace events.

Used by the debug UI. It only reads: a run folder is never written here. A trace that is still
being appended to may end in a partial line; such a line is reported as a warning and skipped.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from bast_agent.modules.registry import STAGE_NAMES

TRACE_ARTIFACT = "trace.jsonl"


@dataclass(frozen=True, slots=True)
class FileEntry:
    """One file of the run folder."""

    name: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class EventEntry:
    """One trace event, as read back from ``trace.jsonl``."""

    ts: str
    event: str
    stage: str | None
    data: dict[str, object]


@dataclass(slots=True)
class StageView:
    """One stage: its outcome, the files it wrote and its own events."""

    name: str
    outcome: str | None = None
    artifacts: list[str] = field(default_factory=list)
    events: list[EventEntry] = field(default_factory=list)


@dataclass(slots=True)
class Timeline:
    """Everything the debug UI shows for one run."""

    files: list[FileEntry] = field(default_factory=list)
    stages: list[StageView] = field(default_factory=list)
    run_events: list[EventEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def build_timeline(run_dir: Path) -> Timeline:
    """Read a run folder and group its trace by stage.

    Every registry stage appears, in order, even when the trace has no event for it, so the UI
    shows the whole path (unimplemented stages included).

    Args:
        run_dir: The ``<runs_root>/<run_id>`` folder.

    Returns:
        The timeline. A missing trace gives empty event lists, not an error.
    """
    timeline = Timeline(files=_files(run_dir))
    stages: dict[str, StageView] = {name: StageView(name=name) for name in STAGE_NAMES}
    for raw in _trace_records(run_dir, timeline):
        stage_value = raw.get("stage")
        data_value = raw.get("data")
        data: dict[str, object] = dict(data_value) if isinstance(data_value, dict) else {}
        event = EventEntry(
            ts=str(raw.get("ts", "")),
            event=str(raw.get("event", "")),
            stage=stage_value if isinstance(stage_value, str) else None,
            data=data,
        )
        if event.stage is None:
            timeline.run_events.append(event)
            continue
        view = stages.setdefault(event.stage, StageView(name=event.stage))
        view.events.append(event)
        if event.event == "stage.completed":
            view.outcome = "ok"
            artifacts = data.get("artifacts")
            if isinstance(artifacts, list):
                view.artifacts = [str(a) for a in artifacts]
        elif event.event == "stage.failed":
            view.outcome = "failed"
        elif event.event == "stage.skipped" and view.outcome is None:
            view.outcome = "skipped"
    timeline.stages = [stages[name] for name in STAGE_NAMES] + [
        view for name, view in stages.items() if name not in STAGE_NAMES
    ]
    return timeline


def _files(run_dir: Path) -> list[FileEntry]:
    return sorted(
        (
            FileEntry(name=p.name, size_bytes=p.stat().st_size)
            for p in run_dir.iterdir()
            if p.is_file()
        ),
        key=lambda f: f.name,
    )


def _trace_records(run_dir: Path, timeline: Timeline) -> list[dict[str, object]]:
    trace = run_dir / TRACE_ARTIFACT
    if not trace.is_file():
        return []
    records: list[dict[str, object]] = []
    for number, line in enumerate(trace.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            timeline.warnings.append(f"{TRACE_ARTIFACT} line {number} is not valid JSON; ignored")
            continue
        if isinstance(value, dict):
            records.append(value)
    return records
