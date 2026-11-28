"""Single-worker background run manager backed by run folders (no database).

Run-folder artifacts written by the API layer:
- ``target.json``: validated target scheme, host, port, and base_url (no credentials).
- ``accounts.json``: list of ``{role, username, password_env}`` (variable names only).
- ``run_config.json``: ``build``, ``gate``, ``run_level``, and ``api_docs`` metadata.
- ``hints.json`` and ``rules_override.json``: written only when provided in the request.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import TYPE_CHECKING, Any

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.domain.run import RunState, RunStatus
from bast_agent.entrypoints.api.errors import ApiError
from bast_agent.entrypoints.api.validation import ValidatedTarget, validate_run_id
from bast_agent.kernel.errors import BastError
from bast_agent.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from bast_agent.entrypoints.api.schemas import CreateRunRequest
    from bast_agent.modules.pipeline import PipelineRunner
    from bast_agent.ports.clock import Clock
    from bast_agent.ports.id_source import IdSource
    from bast_agent.ports.run_store import RunStore

logger = logging.getLogger(__name__)

_ACTIVE_STATES = {RunState.QUEUED, RunState.RUNNING}


class RunManager:
    """Coordinates at most one active background pipeline run and reads status from disk."""

    def __init__(
        self,
        *,
        runs_root: Path,
        store: RunStore,
        clock: Clock,
        ids: IdSource,
        redact: Callable[[object], object],
        runner_factory: Callable[[], PipelineRunner],
    ) -> None:
        """Initialize the run manager with injected runtime dependencies."""
        self._runs_root = runs_root
        self._store = store
        self._clock = clock
        self._ids = ids
        self._redact = redact
        self._runner_factory = runner_factory
        self._lock = threading.Lock()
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
                raw = self._store.read_text(run_id, "status.json")
                status = RunStatus.model_validate_json(raw)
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
                self._store.write_json(run_id, "status.json", updated)
                aborted += 1
        return aborted

    def start_run(self, req: CreateRunRequest, target: ValidatedTarget) -> RunStatus:
        """Create the run folder, persist initial ``QUEUED`` status, and launch worker thread."""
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
            self._write_api_metadata(run_id, req, target)
            self._store.write_json(run_id, "status.json", initial)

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
                args=(run_id, pipeline_req, cancel_event),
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
            raw = self._store.read_text(safe_id, "status.json")
        except BastError as exc:
            raise ApiError(404, "RUN_NOT_FOUND", f"Run '{safe_id}' was not found.") from exc
        return RunStatus.model_validate_json(raw)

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

    def _write_api_metadata(
        self,
        run_id: str,
        req: CreateRunRequest,
        target: ValidatedTarget,
    ) -> None:
        target_data = {
            "base_url": target.base_url,
            "scheme": target.scheme,
            "host": target.host,
            "port": target.port,
        }
        accounts_data = [
            {"role": a.role, "username": a.username, "password_env": a.password_env}
            for a in req.accounts
        ]
        run_config = {
            "build": req.build.model_dump(mode="json"),
            "gate": req.gate.model_dump(mode="json"),
            "run_level": req.run_level,
            "api_docs": req.api_docs.model_dump(mode="json") if req.api_docs else None,
        }
        self._store.write_json(run_id, "target.json", self._redact(target_data))
        self._store.write_json(run_id, "accounts.json", self._redact(accounts_data))
        self._store.write_json(run_id, "run_config.json", self._redact(run_config))
        if req.hints is not None:
            self._store.write_json(run_id, "hints.json", self._redact(req.hints))
        if req.rules_override is not None:
            self._store.write_json(run_id, "rules_override.json", self._redact(req.rules_override))

    def _run_worker(
        self,
        run_id: str,
        pipeline_req: RunRequest,
        cancel_event: threading.Event,
    ) -> None:
        try:
            runner = self._runner_factory()
            runner.run(pipeline_req, run_id=run_id, is_cancelled=cancel_event.is_set)
        except Exception as exc:
            logger.exception("Pipeline execution failed (run_id=%s)", run_id)
            code = exc.code if isinstance(exc, BastError) else "INTERNAL_ERROR"
            self._ensure_error_status(run_id, code)
        finally:
            with self._lock:
                if self._active_run_id == run_id:
                    self._active_run_id = None
                    self._cancel_event = None
                    self._thread = None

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
            self._store.write_json(run_id, "status.json", failed)
