"""``PipelineRunner``: executes the registered stages in order and records what happened.

For one run the runner

1. creates the run id and a ``Tracer`` writing to the run's ``trace.jsonl``,
2. emits ``run.started`` and writes the run's inputs: ``manifest.json`` (``RunManifest``),
   ``request.json`` (``RequestRecord``) and ``document.md`` (the submitted Markdown, with
   secrets redacted),
3. executes every entry of ``ALL_STAGES`` in order. Implemented stages emit
   ``stage.started`` and then ``stage.completed`` or ``stage.failed``; unimplemented stages
   emit only ``stage.skipped`` with a reason,
4. keeps ``status.json`` current (atomic writes) and ends with ``run.completed``.

If anything raises, the stages that have not finished get ``stage.skipped`` (with the cause as
reason), the run ends in ``ERROR`` (or ``CANCELLED`` for ``KeyboardInterrupt``/``SystemExit``),
``run.failed`` is emitted and the exception is re-raised.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from src.domain.request import RunRequest
from src.domain.run import (
    RequestRecord,
    RunConfig,
    RunManifest,
    RunState,
    RunStatus,
    StageOutcome,
)
from src.kernel.errors import BastError, PipelineConfigurationError
from src.kernel.hashing import HASH_PREFIX, sha256_hex
from src.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id, validate_run_id
from src.kernel.redaction import redact
from src.kernel.trace_events import EventName
from src.modules.activity_log import ActivityLog, format_stage_summary, stage_label
from src.modules.registry import ALL_STAGES, STAGE_NAMES, StageSpec
from src.modules.stage import RunCancelled, Stage, StageContext
from src.modules.tracer import Tracer
from src.ports.clock import Clock
from src.ports.id_source import IdSource
from src.ports.llm_provider import (
    LlmFailureLimitError,
    LlmOutputInvalidError,
    LlmUnavailableError,
)
from src.ports.run_store import RunStore
from src.ports.trace import TraceSink

STATUS_ARTIFACT = "status.json"
MANIFEST_ARTIFACT = "manifest.json"
REQUEST_ARTIFACT = "request.json"
DOCUMENT_ARTIFACT = "document.md"
MAX_ERROR_MESSAGE_CHARS = 500
_FINISHED = frozenset({RunState.COMPLETED, RunState.ERROR, RunState.CANCELLED})


@dataclass(frozen=True, slots=True)
class RunnerDeps:
    """Collaborators of the runner (ports or plain callables)."""

    store: RunStore
    clock: Clock
    ids: IdSource
    sink_factory: Callable[[str], TraceSink]
    redactor: Callable[[object], object] = redact
    config: RunConfig = field(default_factory=RunConfig)


@dataclass
class _Progress:
    run_id: str
    started_at: datetime
    outcomes: dict[str, StageOutcome] = field(default_factory=dict)
    current: str | None = None


class PipelineRunner:
    """Runs ``ALL_STAGES`` for one request.

    Args:
        stages: Implementations keyed by stage name; must contain exactly the stages that the
            registry marks as implemented.
        deps: Ports and factories used for storage, time, ids and tracing.

    Raises:
        PipelineConfigurationError: If ``stages`` and the registry disagree.
    """

    def __init__(self, stages: Mapping[str, Stage], deps: RunnerDeps) -> None:
        """Validate the stage mapping against the registry."""
        _check_registry(stages)
        self._stages = dict(stages)
        self._deps = deps

    def run(
        self,
        request: RunRequest,
        *,
        run_id: str | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        only_stage: str | None = None,
        only_stages: frozenset[str] | None = None,
    ) -> RunStatus:
        """Execute the pipeline and return the final status.

        Args:
            request: Run input.
            run_id: Use this run id instead of generating one.
            is_cancelled: Polled before every stage; when it returns true the run stops
                between stages, records ``CANCELLED`` and returns normally.
            only_stage: Run just this stage; every other stage is recorded as skipped with
                reason ``not_requested``. ``None`` runs the whole pipeline.
            only_stages: Run the specified stages in registry order. Use this on runs seeded
                with the upstream artifacts they need, without also supplying ``only_stage``.

        Returns:
            The final ``RunStatus`` (also stored as ``status.json``).

        Raises:
            PipelineConfigurationError: If ``only_stage`` is not a registered stage name.
            BaseException: Whatever a stage raised, after the trace and ``status.json`` were
                completed.
        """
        if only_stage is not None and only_stage not in STAGE_NAMES:
            msg = f"unknown stage: {only_stage}"
            raise PipelineConfigurationError(msg)
        if only_stages is not None and (
            only_stage is not None or not only_stages <= set(STAGE_NAMES)
        ):
            msg = "Specify one set of registered stages"
            raise PipelineConfigurationError(msg)
        selected = frozenset({only_stage}) if only_stage is not None else only_stages
        deps = self._deps
        run_id = (
            validate_run_id(run_id)
            if run_id
            else generate_run_id(deps.clock.now(), deps.ids.token_hex(RUN_ID_TOKEN_BYTES))
        )
        tracer = Tracer(
            deps.sink_factory(run_id),
            run_id=run_id,
            now=deps.clock.now,
            redactor=deps.redactor,
        )
        progress = _Progress(run_id, deps.clock.now())
        tracer.emit(EventName.RUN_STARTED)
        activity = ActivityLog(
            deps.store, run_id=run_id, now=lambda: datetime.now(UTC), redactor=deps.redactor
        )
        ctx = StageContext(
            run_id=run_id,
            store=deps.store,
            is_cancelled=is_cancelled,
            log_activity=activity.record,
        )
        try:
            self._write_inputs(request, ctx, progress)
            for spec in ALL_STAGES:
                if is_cancelled is not None and is_cancelled():
                    raise RunCancelled  # noqa: TRY301 - caught by the handler below on purpose
                progress.current = spec.name
                self._write_status(progress, RunState.RUNNING, stage=spec.name)
                if selected is not None and spec.name not in selected:
                    tracer.emit(
                        EventName.STAGE_SKIPPED, stage=spec.name, data={"reason": "not_requested"}
                    )
                    progress.outcomes[spec.name] = StageOutcome.SKIPPED
                    continue
                progress.outcomes[spec.name] = self._execute(spec, request, ctx, tracer)
        except RunCancelled as exc:
            return self._abort(exc, tracer, progress)
        except BaseException as exc:
            self._abort(exc, tracer, progress)
            raise
        completed_stage = next(
            (name for name in reversed(STAGE_NAMES) if progress.outcomes[name] is StageOutcome.OK),
            None,
        )
        status = self._write_status(progress, RunState.COMPLETED, stage=completed_stage)
        tracer.emit(EventName.RUN_COMPLETED, data={"state": RunState.COMPLETED.value})
        return status

    def _write_inputs(self, request: RunRequest, ctx: StageContext, progress: _Progress) -> None:
        document = request.document
        try:
            raw: bytes | None = document.markdown.encode("utf-8")
        except UnicodeEncodeError:
            raw = None  # ingest reports DocumentInvalidEncodingError as a stage failure
        manifest = RunManifest(
            **self._deps.config.model_dump(),
            run_id=progress.run_id,
            created_at=progress.started_at,
            stages=STAGE_NAMES,
        )
        ctx.write_json(MANIFEST_ARTIFACT, manifest)
        record = RequestRecord(
            doc_id=document.doc_id,
            version=document.version,
            document_hash=None if raw is None else f"{HASH_PREFIX}{sha256_hex(raw)}",
        )
        ctx.write_json(REQUEST_ARTIFACT, record)
        if raw is not None:
            # secrets never reach the run folder: known secret values are scrubbed from the copy
            ctx.write_text(DOCUMENT_ARTIFACT, str(self._deps.redactor(document.markdown)))

    def _execute(
        self, spec: StageSpec, request: RunRequest, ctx: StageContext, tracer: Tracer
    ) -> StageOutcome:
        if not spec.implemented:
            tracer.emit(EventName.STAGE_SKIPPED, stage=spec.name, data={"reason": spec.skip_reason})
            return StageOutcome.SKIPPED
        tracer.emit(EventName.STAGE_STARTED, stage=spec.name)
        ctx.log(spec.name, f"شروع {stage_label(spec.name)}...", level="running")
        try:
            result = self._stages[spec.name].run(request, ctx)
        except BaseException as exc:
            failure = _failure_data(exc)
            tracer.emit(EventName.STAGE_FAILED, stage=spec.name, data=failure)
            ctx.log(
                spec.name,
                f"خطا در {stage_label(spec.name)}: {failure['error_code']}",
                level="error",
                details=failure,
            )
            raise
        tracer.emit(
            EventName.STAGE_COMPLETED,
            stage=spec.name,
            data={"artifacts": result.artifact_paths(), "summary": result.summary},
        )
        ctx.log(
            spec.name,
            format_stage_summary(spec.name, result.summary),
            level="done",
            details=result.summary,
        )
        return StageOutcome.OK

    def _abort(self, exc: BaseException, tracer: Tracer, progress: _Progress) -> RunStatus:
        """Record a failed or cancelled run: skip what never finished, write the final status."""
        cancelled = not isinstance(exc, Exception)
        culprit = progress.current
        if culprit is not None and culprit not in progress.outcomes:
            progress.outcomes[culprit] = StageOutcome.FAILED
        cause = "cancelled" if cancelled else "upstream_failed"
        reason = f"{cause}:{culprit or 'run_input'}"
        for spec in ALL_STAGES:
            if spec.name not in progress.outcomes:
                tracer.emit(EventName.STAGE_SKIPPED, stage=spec.name, data={"reason": reason})
                progress.outcomes[spec.name] = StageOutcome.SKIPPED
        state = RunState.CANCELLED if cancelled else RunState.ERROR
        code = _error_code(exc)
        status = self._write_status(progress, state, stage=culprit, error_code=code)
        tracer.emit(EventName.RUN_FAILED, data={"state": state.value, "error_code": code})
        return status

    def _write_status(
        self,
        progress: _Progress,
        state: RunState,
        *,
        stage: str | None,
        error_code: str | None = None,
    ) -> RunStatus:
        status = RunStatus(
            run_id=progress.run_id,
            state=state,
            stage=stage,
            started_at=progress.started_at,
            finished_at=self._deps.clock.now() if state in _FINISHED else None,
            stage_outcomes=dict(progress.outcomes),
            error_code=error_code,
        )
        self._deps.store.write_json(progress.run_id, STATUS_ARTIFACT, status)
        return status


def _failure_data(exc: BaseException) -> dict[str, object]:
    return {
        "error_class": type(exc).__name__,
        "error_code": _error_code(exc),
        "error_message": str(exc)[:MAX_ERROR_MESSAGE_CHARS],
    }


_LLM_ERROR_CODES: tuple[tuple[type[BaseException], str], ...] = (
    (LlmFailureLimitError, "LLM_FAILURE_LIMIT"),
    (LlmUnavailableError, "LLM_UNAVAILABLE"),
    (LlmOutputInvalidError, "LLM_OUTPUT_INVALID"),
)


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, BastError):
        return exc.code
    if isinstance(exc, KeyboardInterrupt):
        return "KEYBOARD_INTERRUPT"
    if isinstance(exc, SystemExit):
        return "SYSTEM_EXIT"
    for klass, code in _LLM_ERROR_CODES:
        if isinstance(exc, klass):
            return code
    return "UNEXPECTED_ERROR" if isinstance(exc, Exception) else "CANCELLED"


def _check_registry(stages: Mapping[str, Stage]) -> None:
    unknown = set(stages) - set(STAGE_NAMES)
    if unknown:
        msg = f"stages not in the registry: {sorted(unknown)}"
        raise PipelineConfigurationError(msg)
    for spec in ALL_STAGES:
        if spec.implemented and spec.name not in stages:
            msg = f"stage {spec.name} is marked implemented but has no implementation"
            raise PipelineConfigurationError(msg)
        if not spec.implemented and spec.name in stages:
            msg = f"stage {spec.name} has an implementation but is not marked implemented"
            raise PipelineConfigurationError(msg)
