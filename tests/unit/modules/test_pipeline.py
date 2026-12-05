"""Unit tests for ``PipelineRunner``: run files, stage events, failures and wiring."""

import json
from unittest.mock import patch

import pytest

from bast_agent.adapters.markdown.parser import MarkdownDocumentParser
from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.domain.run import RunState, StageOutcome, StageResult
from bast_agent.kernel.errors import (
    DocumentEmptyError,
    DocumentInvalidEncodingError,
    PipelineConfigurationError,
)
from bast_agent.kernel.trace_events import EventName
from bast_agent.modules.default_stages import build_default_stages
from bast_agent.modules.doc_analysis.analysis_package import load_package
from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits
from bast_agent.modules.pipeline import PipelineRunner, RunnerDeps
from bast_agent.modules.registry import STAGE_NAMES
from bast_agent.modules.stage import StageContext
from tests.fakes.llm import ScriptedLlm
from tests.fakes.trace_sink import FailingSink

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"
PENDING_STAGES = (
    "s06_system_map",
    "s07_objectives",
    "s09_adjudicator",
)
SECRET = "sk-FAKEFAKEFAKEFAKE0123456789"


def request_with(markdown: str) -> RunRequest:
    return RunRequest(document=DocumentInput(doc_id="d", version="1", markdown=markdown))


class CancellingStage:
    name = "s01_ingest"

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        raise KeyboardInterrupt


def test_successful_run_writes_its_files_and_one_event_per_stage(
    make_runner, store, sink, run_request
):
    with patch.object(store, "write_json", wraps=store.write_json) as write_json:
        status = make_runner().run(run_request, run_id=RUN_ID)

    matrix_writes = [
        call.args[1]
        for call in write_json.call_args_list
        if call.args[1] in {"matrix.json", "analysis_manifest.json"}
    ]
    assert matrix_writes == ["matrix.json", "analysis_manifest.json"]

    assert status.state is RunState.COMPLETED
    assert status.stage_outcomes["s01_ingest"] is StageOutcome.OK
    assert status.stage_outcomes["s02_extract"] is StageOutcome.OK
    assert status.stage_outcomes["s03_structural_check"] is StageOutcome.OK
    assert status.stage_outcomes["s04_semantic_judge"] is StageOutcome.OK
    assert status.stage_outcomes["s05_matrix"] is StageOutcome.OK
    assert all(status.stage_outcomes[n] is StageOutcome.SKIPPED for n in PENDING_STAGES)
    package = load_package(StageContext(run_id=RUN_ID, store=store))
    assert package.manifest.complete is False
    assert package.artifacts["matrix.json"]["global_incomplete"] is True
    written = {name for (run, name) in store.files if run == RUN_ID}
    assert written == {
        "manifest.json",
        "request.json",
        "document.md",
        "blocks.json",
        "model.raw.json",
        "llm_progress.json",
        "model.json",
        "model_report.md",
        "structural_model.json",
        "structural_report.md",
        "analysis_intake.json",
        "source_review.json",
        "reconciliation.json",
        "semantic_model.json",
        "semantic_review.json",
        "semantic_report.md",
        "matrix.json",
        "analysis_manifest.json",
        "probes.json",
        "summary.json",
        "status.json",
    }

    names = [e.event for e in sink.events]
    assert names[0] is EventName.RUN_STARTED
    assert names[-1] is EventName.RUN_COMPLETED
    assert names.count(EventName.STAGE_SKIPPED) == len(STAGE_NAMES) - 7
    completed = next(e for e in sink.events if e.event is EventName.STAGE_COMPLETED)
    assert completed.stage == "s01_ingest"
    assert completed.data["artifacts"] == ["blocks.json"]


def test_skipped_stages_say_why_they_were_not_run(make_runner, sink, run_request):
    make_runner().run(run_request, run_id=RUN_ID)
    skipped = [e for e in sink.events if e.event is EventName.STAGE_SKIPPED]
    assert skipped[0].stage == "s06_system_map"
    assert str(skipped[0].data["reason"]).startswith("not_implemented:")


def test_pipeline_can_run_a_selected_group_without_repeating_other_stages(
    make_runner, sink, run_request
):
    status = make_runner().run(
        run_request, run_id=RUN_ID, only_stages=frozenset({"s01_ingest", "s02_extract"})
    )
    assert status.stage_outcomes["s01_ingest"] is StageOutcome.OK
    assert status.stage_outcomes["s02_extract"] is StageOutcome.OK
    assert status.stage_outcomes["s03_structural_check"] is StageOutcome.SKIPPED
    assert [event.stage for event in sink.events if event.event is EventName.STAGE_STARTED] == [
        "s01_ingest",
        "s02_extract",
    ]


def test_status_file_is_valid_json_with_final_state(make_runner, store, run_request):
    make_runner().run(run_request, run_id=RUN_ID)
    status = json.loads(store.read_text(RUN_ID, "status.json"))
    assert status["state"] == "COMPLETED"
    assert status["finished_at"] is not None


def test_run_id_is_generated_from_clock_and_id_source_when_not_given(make_runner, run_request):
    status = make_runner().run(run_request)
    assert status.run_id == "20261125T101500Z-000001"


def test_failing_stage_is_traced_and_later_stages_are_skipped_with_the_cause(
    make_runner, store, sink
):
    runner = make_runner()
    with pytest.raises(DocumentEmptyError):
        runner.run(request_with("   "), run_id=RUN_ID)

    failed = next(e for e in sink.events if e.event is EventName.STAGE_FAILED)
    assert failed.stage == "s01_ingest"
    assert failed.data["error_code"] == "DOCUMENT_EMPTY"
    skipped = [e for e in sink.events if e.event is EventName.STAGE_SKIPPED]
    assert skipped[0].data["reason"] == "upstream_failed:s01_ingest"
    assert sink.events[-1].event is EventName.RUN_FAILED
    status = json.loads(store.read_text(RUN_ID, "status.json"))
    assert (status["state"], status["stage"], status["error_code"]) == (
        "ERROR",
        "s01_ingest",
        "DOCUMENT_EMPTY",
    )
    assert status["stage_outcomes"]["s01_ingest"] == "failed"


def test_keyboard_interrupt_cancels_the_run_and_is_re_raised(store, sink, clock, ids):
    deps = RunnerDeps(store=store, clock=clock, ids=ids, sink_factory=lambda _rid: sink)
    default = build_default_stages(
        parser=MarkdownDocumentParser(),
        limits=IngestLimits(max_document_bytes=2_000_000, max_block_bytes=6_000),
        redact=lambda value: value,
        llm=ScriptedLlm(),
        reviewer=ScriptedLlm(),
        clock=clock,
    )
    runner = PipelineRunner({**default, "s01_ingest": CancellingStage()}, deps)
    with pytest.raises(KeyboardInterrupt):
        runner.run(request_with("# A\n\ntext\n"), run_id=RUN_ID)
    status = json.loads(store.read_text(RUN_ID, "status.json"))
    assert status["state"] == "CANCELLED"
    assert status["error_code"] == "KEYBOARD_INTERRUPT"
    assert sink.events[-1].event is EventName.RUN_FAILED


def test_secrets_are_redacted_in_the_stored_document(make_runner, store):
    make_runner().run(request_with(f"# A\n\nkey {SECRET} here\n"), run_id=RUN_ID)
    stored = store.read_text(RUN_ID, "document.md")
    assert SECRET not in stored
    assert "[REDACTED]" in stored


def test_invalid_utf8_text_has_no_document_hash_and_fails_in_ingest(make_runner, store):
    with pytest.raises(DocumentInvalidEncodingError):
        make_runner().run(request_with("# A\n\n\ud800\n"), run_id=RUN_ID)
    request = json.loads(store.read_text(RUN_ID, "request.json"))
    assert request["document_hash"] is None
    assert "document.md" not in {name for (_, name) in store.files}


def test_a_failing_sink_surfaces_its_error(store, clock, ids, run_request):
    deps = RunnerDeps(store=store, clock=clock, ids=ids, sink_factory=lambda _rid: FailingSink())
    stages = build_default_stages(
        parser=MarkdownDocumentParser(),
        limits=IngestLimits(max_document_bytes=2_000_000, max_block_bytes=6_000),
        redact=lambda value: value,
        llm=ScriptedLlm(),
        reviewer=ScriptedLlm(),
        clock=clock,
    )
    runner = PipelineRunner(stages, deps)
    with pytest.raises(OSError, match="sink is broken"):
        runner.run(run_request, run_id=RUN_ID)


def test_registry_and_implementations_must_agree(store, clock, ids, sink):
    deps = RunnerDeps(store=store, clock=clock, ids=ids, sink_factory=lambda _rid: sink)
    with pytest.raises(PipelineConfigurationError, match="no implementation"):
        PipelineRunner({}, deps)
    with pytest.raises(PipelineConfigurationError, match="not in the registry"):
        PipelineRunner({"s99_unknown": CancellingStage()}, deps)


def test_clock_drives_timestamps_in_the_status_file(make_runner, store, run_request):
    make_runner().run(run_request, run_id=RUN_ID)
    status = json.loads(store.read_text(RUN_ID, "status.json"))
    assert status["started_at"].startswith("2026-11-25T10:15:00")


def test_run_stage_executes_only_the_specified_stage_and_skips_others(
    make_runner, store, sink, run_request
):
    """Resume capability: run only s01, then later run only s02 from that state."""
    runner = make_runner()

    # Act: run only s01_ingest
    status = runner.run(run_request, run_id=RUN_ID, only_stage="s01_ingest")

    # Assert: only s01 ran, others are skipped
    assert status.state is RunState.COMPLETED
    assert status.stage_outcomes["s01_ingest"] is StageOutcome.OK
    assert status.stage_outcomes["s02_extract"] is StageOutcome.SKIPPED
    assert status.stage_outcomes["s03_structural_check"] is StageOutcome.SKIPPED
    assert all(status.stage_outcomes[n] is StageOutcome.SKIPPED for n in PENDING_STAGES)

    # Only s01 artifacts should exist
    written = {name for (run, name) in store.files if run == RUN_ID}
    assert "blocks.json" in written
    assert "model.json" not in written
    assert "model_report.md" not in written

    # Events: only s01 events, not s02
    stage_events = [
        e
        for e in sink.events
        if e.event in (EventName.STAGE_STARTED, EventName.STAGE_COMPLETED, EventName.STAGE_SKIPPED)
    ]
    s01_started = next(
        (e for e in stage_events if e.stage == "s01_ingest" and e.event is EventName.STAGE_STARTED),
        None,
    )
    s02_started = next(
        (
            e
            for e in stage_events
            if e.stage == "s02_extract" and e.event is EventName.STAGE_STARTED
        ),
        None,
    )
    assert s01_started is not None
    assert s02_started is None
