"""Single-worker background run manager backed by run folders (no database).

Run-folder artifacts written by the API layer:
- ``target.json``: validated target scheme, host, port, and base_url (no credentials).
- ``accounts.json``: list of ``{role, username, password_env}`` (variable names only).
- ``run_config.json``: ``build``, ``gate``, ``run_level``, ``api_docs`` and ``document``
  (id and version) metadata.
- ``hints.json`` and ``rules_override.json``: written only when provided in the request.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from src.domain.request import DocumentInput, RunRequest
from src.domain.run import RunState, RunStatus
from src.domain.system_map import AccountRef
from src.entrypoints.api.errors import ApiError
from src.entrypoints.api.openapi_fetch import OPENAPI_PATH, fetch_openapi
from src.entrypoints.api.run_metadata import read_run_inputs, write_api_metadata
from src.entrypoints.api.status_io import StatusIO
from src.entrypoints.api.validation import ValidatedTarget, validate_run_id
from src.kernel.errors import BastError
from src.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id
from src.modules.default_stages import TargetInputs

if TYPE_CHECKING:
    from pathlib import Path

    from src.entrypoints.api.schemas import CreateRunRequest
    from src.modules.pipeline import PipelineRunner
    from src.ports.clock import Clock
    from src.ports.id_source import IdSource
    from src.ports.run_store import RunStore


logger = logging.getLogger(__name__)

_ACTIVE_STATES = {RunState.QUEUED, RunState.RUNNING}


class RunManager:
    """Coordinates at most one active background pipeline run and reads status from disk."""

    def __init__(
        self,
        *,
        runs_root: Path,
        deps: RunManagerDeps,
    ) -> None:
        """Initialize the run manager with injected runtime dependencies.

        ``target_inputs_factory`` builds stage-8 inputs for one run (probe and OpenAPI document);
        when it is ``None`` every run has no target and stage 8 records that it did not probe.
        """
        self._runs_root = runs_root
        self._store = deps.store
        self._clock = deps.clock
        self._ids = deps.ids
        self._redact = deps.redact
        self._runner_factory = deps.runner_factory
        self._target_inputs_factory = deps.target_inputs_factory
        self._lock = threading.Lock()
        self._status_io = StatusIO(deps.store)
        self._active_run_id: str | None = None
        self._cancel_event: threading.Event | None = None
        self._thread: threading.Thread | None = None

    def reconcile_interrupted_runs(self) -> int:
        """Mark any leftover ``QUEUED`` or ``RUNNING`` runs from a prior process as ``ABORTED``."""
        if not self._runs_root.exists():
            return 0
        aborted = 0
        for child in sorted(self._runs_root.iterdir()):
            if not child.is_dir():
                continue
            run_id = child.name
            try:
                status = self._status_io.read(run_id)
            except (BastError, ValueError, OSError):
                continue
            if status.state in _ACTIVE_STATES:
                updated = RunStatus(
                    run_id=status.run_id,
                    state=RunState.ABORTED,
                    stage=status.stage,
                    started_at=status.started_at,
                    finished_at=self._clock.now(),
                    stage_outcomes=dict(status.stage_outcomes),
                    error_code="service_restarted",
                )
                self._status_io.write(run_id, updated)
                aborted += 1
        return aborted

    def start_run(self, req: CreateRunRequest, target: ValidatedTarget) -> RunStatus:
        """Create the run folder, persist initial ``QUEUED`` status, and launch worker thread."""
        self._wait_if_active_run_finished()
        with self._lock:
            if self._active_run_id is not None:
                raise ApiError(
                    409,
                    "RUN_IN_PROGRESS",
                    f"Another run is already in progress: {self._active_run_id}",
                )

            run_id = generate_run_id(self._clock.now(), self._ids.token_hex(RUN_ID_TOKEN_BYTES))
            initial = RunStatus(
                run_id=run_id,
                state=RunState.QUEUED,
                stage=None,
                started_at=self._clock.now(),
            )
            write_api_metadata(
                store=self._store, redact=self._redact, run_id=run_id, req=req, target=target
            )
            self._status_io.write(run_id, initial)

            cancel_event = threading.Event()
            pipeline_req = RunRequest(
                document=DocumentInput(
                    doc_id=req.document.doc_id,
                    version=req.document.version,
                    markdown=req.document.markdown,
                )
            )
            thread = threading.Thread(
                target=self._run_worker,
                args=(
                    _WorkerJob(
                        run_id=run_id,
                        pipeline_req=pipeline_req,
                        cancel_event=cancel_event,
                        target=target,
                        token_env=_token_env(req),
                        accounts=_account_refs(req),
                        openapi_path=_openapi_path(req),
                    ),
                ),
                name=f"bast-run-{run_id}",
                daemon=True,
            )
            self._active_run_id = run_id
            self._cancel_event = cancel_event
            self._thread = thread
            thread.start()
            return initial

    def get_status(self, run_id: str) -> RunStatus:
        """Load ``status.json`` for ``run_id`` from the run folder."""
        safe_id = validate_run_id(run_id)
        try:
            return self._status_io.read(safe_id)
        except BastError as exc:
            raise ApiError(404, "RUN_NOT_FOUND", f"Run '{safe_id}' was not found.") from exc

    def get_run_inputs(self, run_id: str) -> dict[str, Any]:
        """Return the target, document and build inputs stored for ``run_id``."""
        return read_run_inputs(self._store, run_id)

    def get_report(self, run_id: str) -> dict[str, Any]:
        """Return parsed ``summary.json`` if the run is finished and the report exists."""
        status = self.get_status(run_id)
        if status.state in _ACTIVE_STATES:
            raise ApiError(409, "REPORT_NOT_READY", "Run is still in progress.")
        try:
            raw = self._store.read_text(status.run_id, "summary.json")
        except BastError as exc:
            raise ApiError(
                409,
                "REPORT_NOT_READY",
                "Report summary is not available for this run.",
            ) from exc
        parsed: dict[str, Any] = json.loads(raw)
        return parsed

    def get_report_markdown(self, run_id: str) -> str:
        """Return ``final_report.md`` text if the run is finished and the report exists."""
        status = self.get_status(run_id)
        if status.state in _ACTIVE_STATES:
            raise ApiError(409, "REPORT_NOT_READY", "Run is still in progress.")
        try:
            return self._store.read_text(status.run_id, "final_report.md")
        except BastError as exc:
            raise ApiError(
                409,
                "REPORT_NOT_READY",
                "Markdown report is not available for this run.",
            ) from exc

    def cancel_run(self, run_id: str) -> RunStatus:
        """Signal cancellation for an active run; returns 409 if already finished."""
        status = self.get_status(run_id)
        if status.state not in _ACTIVE_STATES:
            raise ApiError(
                409,
                "RUN_ALREADY_FINISHED",
                f"Run '{status.run_id}' has already finished with state {status.state.value}.",
            )
        with self._lock:
            if self._active_run_id == status.run_id and self._cancel_event is not None:
                self._cancel_event.set()
        return status

    def _run_worker(self, job: _WorkerJob) -> None:
        run_id = job.run_id
        inputs: TargetInputs | None = None
        try:
            self._mark_running(run_id)
            inputs = self._prepare_target_inputs(job)
            runner = self._runner_factory(inputs)
            runner.run(job.pipeline_req, run_id=run_id, is_cancelled=job.cancel_event.is_set)
        except Exception as exc:
            logger.exception("Pipeline execution failed (run_id=%s)", run_id)
            code = exc.code if isinstance(exc, BastError) else "INTERNAL_ERROR"
            self._ensure_error_status(run_id, code)
        finally:
            _close_probe(inputs)
            with self._lock:
                if self._active_run_id == run_id:
                    self._active_run_id = None
                    self._cancel_event = None
                    self._thread = None

    def _prepare_target_inputs(self, job: _WorkerJob) -> TargetInputs | None:
        if self._target_inputs_factory is None:
            return None
        inputs = self._target_inputs_factory(job.target, job.token_env, job.cancel_event)
        if inputs is None:
            return None
        if job.accounts and not inputs.accounts:
            inputs = replace(inputs, accounts=job.accounts)
        if job.openapi_path and job.openapi_path != OPENAPI_PATH:
            custom_doc = fetch_openapi(
                inputs.probe,
                timeout_seconds=2.0,
                cancel_event=job.cancel_event,
                path=job.openapi_path,
                close_on_abandon=False,
            )
            if not custom_doc:
                logger.warning("Custom OpenAPI fetch failed for %s", job.openapi_path)
            inputs = replace(inputs, openapi=custom_doc)
        return inputs

    def _wait_if_active_run_finished(self) -> None:
        with self._lock:
            active_id = self._active_run_id
            thread = self._thread
        if active_id is None or thread is None:
            return
        try:
            status = self.get_status(active_id)
        except ApiError:
            return
        if status.state not in _ACTIVE_STATES:
            thread.join(timeout=1.0)

    def _mark_running(self, run_id: str) -> None:
        try:
            current = self.get_status(run_id)
        except ApiError:
            return
        if current.state == RunState.QUEUED:
            running = RunStatus(
                run_id=current.run_id,
                state=RunState.RUNNING,
                stage=current.stage,
                started_at=current.started_at,
                stage_outcomes=dict(current.stage_outcomes),
            )
            self._status_io.write(run_id, running)

    def _ensure_error_status(self, run_id: str, code: str) -> None:
        try:
            current = self.get_status(run_id)
        except ApiError:
            return
        if current.state in _ACTIVE_STATES:
            failed = RunStatus(
                run_id=current.run_id,
                state=RunState.ERROR,
                stage=current.stage,
                started_at=current.started_at,
                finished_at=self._clock.now(),
                stage_outcomes=dict(current.stage_outcomes),
                error_code=code,
            )
            self._status_io.write(run_id, failed)


TargetInputsFactory = Callable[[ValidatedTarget, str | None, threading.Event], TargetInputs | None]


@dataclass(frozen=True)
class RunManagerDeps:
    """Collaborators of the run manager (injected by the composition root)."""

    store: RunStore
    clock: Clock
    ids: IdSource
    redact: Callable[[object], object]
    runner_factory: Callable[[TargetInputs | None], PipelineRunner]
    target_inputs_factory: TargetInputsFactory | None = None


@dataclass(frozen=True, slots=True)
class _WorkerJob:
    """Everything the background worker of one run needs."""

    run_id: str
    pipeline_req: RunRequest
    cancel_event: threading.Event
    target: ValidatedTarget
    token_env: str | None
    accounts: tuple[AccountRef, ...] = ()
    openapi_path: str | None = None


def _token_env(req: CreateRunRequest) -> str | None:
    """Name of the environment variable holding the test system's bearer token, if requested."""
    return req.target.token_env


def _account_refs(req: CreateRunRequest) -> tuple[AccountRef, ...]:
    return tuple(
        AccountRef(role=acc.role, username=acc.username, password_env=acc.password_env)
        for acc in req.accounts
    )


def _close_probe(inputs: TargetInputs | None) -> None:
    if inputs is None:
        return
    close = getattr(inputs.probe, "close", None)
    if callable(close):
        with contextlib.suppress(OSError):
            close()


def _openapi_path(req: CreateRunRequest) -> str | None:
    if req.api_docs is None:
        return None
    parsed = urlparse(req.api_docs.openapi_url)
    if not parsed.path:
        return None
    return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
