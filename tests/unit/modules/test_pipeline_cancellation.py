"""Unit tests for cooperative cancellation of ``PipelineRunner``."""

import pytest

from src.domain.request import RunRequest
from src.domain.run import RunConfig, RunState, StageOutcome, StageResult
from src.modules.pipeline import PipelineRunner, RunnerDeps
from src.modules.stage import Stage, StageContext
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock, FakeIdSource
from tests.fakes.trace_sink import InMemoryTraceSink

pytestmark = pytest.mark.unit

RUN_ID = "20261128T120000Z-000abc"


class _CancellingIngest:
    """Stage 1 double that flips the cancel flag as it finishes."""

    name = "s01_ingest"

    def __init__(self, flag: list[bool]) -> None:
        self._flag = flag

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        del request, ctx
        self._flag[0] = True
        return StageResult(stage=self.name)


class _RecordingExtract:
    """Stage 2 double that records whether it ran."""

    name = "s02_extract"

    def __init__(self) -> None:
        self.called = False

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        del request, ctx
        self.called = True
        return StageResult(stage=self.name)


class _NoopStage:
    """Stands in for a later implemented stage so the runner's registry check passes."""

    def __init__(self, name: str) -> None:
        self.name = name

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        del request, ctx
        return StageResult(stage=self.name)


def _with_later_stages(stages: dict[str, Stage]) -> dict[str, Stage]:
    """Add implemented stages that these cancellation tests do not exercise."""
    return {
        **stages,
        "s03_structural_check": _NoopStage("s03_structural_check"),
        "s04_semantic_judge": _NoopStage("s04_semantic_judge"),
        "s05_matrix": _NoopStage("s05_matrix"),
        "s06_system_map": _NoopStage("s06_system_map"),
        "s07_objectives": _NoopStage("s07_objectives"),
        "s08_agent_loop": _NoopStage("s08_agent_loop"),
        "s09_adjudicator": _NoopStage("s09_adjudicator"),
        "s10_report": _NoopStage("s10_report"),
    }


def _runner(stages: dict[str, Stage], sink: InMemoryTraceSink) -> PipelineRunner:
    clock = FakeClock()
    deps = RunnerDeps(
        store=InMemoryRunStore(),
        clock=clock,
        ids=FakeIdSource(),
        sink_factory=lambda _run_id: sink,
        redactor=lambda value: value,
        config=RunConfig(code_version="test"),
    )
    return PipelineRunner(_with_later_stages(stages), deps)


def test_run_stops_between_stages_when_cancel_is_requested(run_request: RunRequest) -> None:
    """Cancel set during stage 1 skips stage 2 and ends the run as CANCELLED without raising."""
    flag = [False]
    extract = _RecordingExtract()
    runner = _runner(
        {"s01_ingest": _CancellingIngest(flag), "s02_extract": extract},
        InMemoryTraceSink(),
    )

    status = runner.run(run_request, run_id=RUN_ID, is_cancelled=lambda: flag[0])

    assert status.state is RunState.CANCELLED
    assert status.error_code == "CANCELLED"
    assert status.stage_outcomes["s01_ingest"] is StageOutcome.OK
    assert status.stage_outcomes["s02_extract"] is StageOutcome.SKIPPED
    assert extract.called is False


def test_run_cancelled_before_first_stage_runs_nothing(run_request: RunRequest) -> None:
    """A cancel requested before the run starts skips every implemented stage."""
    extract = _RecordingExtract()
    ingest = _CancellingIngest([False])
    runner = _runner({"s01_ingest": ingest, "s02_extract": extract}, InMemoryTraceSink())

    status = runner.run(run_request, run_id=RUN_ID, is_cancelled=lambda: True)

    assert status.state is RunState.CANCELLED
    assert status.stage_outcomes["s01_ingest"] is StageOutcome.SKIPPED
    assert extract.called is False
