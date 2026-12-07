"""Read-only view of one run folder: its files, its stages and its trace events.

Used by the debug UI. It only reads: a run folder is never written here. A trace that is still
being appended to may end in a partial line; such a line is reported as a warning and skipped.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from stat import S_ISREG

from src.domain.run import RunState
from src.kernel.run_layout import CONSOLE_FILES, console_path, numbered_outputs
from src.modules.registry import STAGE_NAMES

TRACE_ARTIFACT = "trace.jsonl"
_LIVE_ARTIFACTS = {
    "s03_structural_check": (
        "structural_model.json",
        "structural_report.md",
        "analysis_intake.json",
    ),
    "s04_semantic_judge": ("semantic_model.json", "semantic_review.json", "semantic_report.md"),
    "s05_matrix": ("matrix.json", "analysis_manifest.json"),
    "s06_system_map": ("api_catalog.json", "system_map.json"),
    "s07_objectives": ("objectives.json", "objectives_report.md"),
    "s08_agent_loop": ("probes.json", "execution_results.json"),
    "s09_adjudicator": ("findings.json",),
    "s10_report": ("summary.json", "final_report.md"),
}
_STAGE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("s04-", "s04_semantic_judge"),
    ("s06-", "s06_system_map"),
    ("s07-", "s07_objectives"),
    ("s08-", "s08_agent_loop"),
    ("s10-", "s10_report"),
)


@dataclass(frozen=True, slots=True)
class FileEntry:
    """One file of the run folder."""

    name: str
    size_bytes: int
    relative_path: str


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
    active_stage: str | None = None
    llm_calls: list[dict[str, object]] = field(default_factory=list)
    activity: list[dict[str, object]] = field(default_factory=list)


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
    visible_files = {file.name for file in timeline.files}
    for name, artifacts in _LIVE_ARTIFACTS.items():
        view = stages[name]
        if view.outcome in (None, "failed") and any(
            event.event == "stage.started" for event in view.events
        ):
            view.artifacts = [artifact for artifact in artifacts if artifact in visible_files]
    timeline.active_stage = _active_stage(run_dir, stages)
    timeline.llm_calls = _llm_calls(run_dir)
    timeline.activity = _activity_entries(run_dir)
    return timeline


def _active_stage(run_dir: Path, stages: dict[str, StageView]) -> str | None:
    status = _read_object(console_path(run_dir, "status.json"))
    stage = status.get("stage")
    if status.get("state") != RunState.RUNNING or not isinstance(stage, str):
        return None
    view = stages.get(stage)
    if view and view.outcome is None and any(e.event == "stage.started" for e in view.events):
        return view.name
    return None


def _read_object(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _stage_for_call(call: dict[str, object]) -> str:
    explicit = call.get("stage")
    if isinstance(explicit, str) and explicit:
        return explicit
    batch_id = str(call.get("batch_id", ""))
    for prefix, stage_name in _STAGE_PREFIXES:
        if batch_id.startswith(prefix):
            return stage_name
    return "s02_extract"


def _llm_calls(run_dir: Path) -> list[dict[str, object]]:
    calls = _read_object(console_path(run_dir, "llm_progress.json")).get("calls")
    if not isinstance(calls, list):
        return []
    return [{**call, "stage": _stage_for_call(call)} for call in calls if isinstance(call, dict)]


def _activity_entries(run_dir: Path) -> list[dict[str, object]]:
    entries = _read_object(console_path(run_dir, "activity_log.json")).get("entries")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def _files(run_dir: Path) -> list[FileEntry]:
    numbered = sorted(numbered_outputs(run_dir).items(), key=lambda entry: entry[1][0])
    paths = {name: path for name, (_, path) in numbered}
    for path in sorted(run_dir.iterdir()):
        paths.setdefault(path.name, path)
    for name in sorted(CONSOLE_FILES):
        paths[name] = console_path(run_dir, name)
    files = []
    for name, path in paths.items():
        if path.name.startswith(".tmp-") and path.suffix == ".part":
            continue
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        if S_ISREG(info.st_mode):
            files.append(
                FileEntry(
                    name=name,
                    size_bytes=info.st_size,
                    relative_path=path.relative_to(run_dir).as_posix(),
                )
            )
    return files


def _trace_records(run_dir: Path, timeline: Timeline) -> list[dict[str, object]]:
    trace = console_path(run_dir, TRACE_ARTIFACT)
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
