"""Runs of the debug console: one background run at a time, through a stage or all stages."""

from __future__ import annotations

import contextlib
import inspect
import json
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from src.adapters.storage.fs_run_store import FsRunStore
from src.domain.request import DocumentInput, RunRequest
from src.entrypoints.bootstrap import build_runner, build_runtime
from src.entrypoints.settings import Settings
from src.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id
from src.kernel.redaction import redact
from src.kernel.run_layout import console_path
from src.modules.default_stages import TargetInputs
from src.modules.registry import STAGE_NAMES

if TYPE_CHECKING:
    from pathlib import Path

    from src.domain.run import RunStatus

_ALL = "all"
_STATUS_FILE = "status.json"
_TRACE_FILE = "trace.jsonl"
_INTERRUPTED_STATES = {"RUNNING", "QUEUED"}


class StageRunner(Protocol):
    """What the console needs from the pipeline (``PipelineRunner`` satisfies it)."""

    def run(
        self,
        request: RunRequest,
        *,
        run_id: str | None = None,
        only_stages: frozenset[str] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RunStatus:
        """Run the pipeline through selected stages, and return the final status."""
        ...


RunnerFactory = Callable[[TargetInputs | None], StageRunner]


class RunInProgressError(Exception):
    """Raised when a stage run is requested while another one is still active."""


class _RunStarter:
    """Runs through one stage (or all stages) in a background run; one at a time.

    The active run can be stopped by id. A run folder that still says RUNNING but has no
    thread (the console was restarted) is marked ABORTED when someone asks to stop it.
    """

    def __init__(self, runs_root: Path, factory: RunnerFactory) -> None:
        self._store = FsRunStore(runs_root)
        self._factory = factory
        self._lock = threading.Lock()
        self._active_id: str | None = None
        self._cancel: threading.Event | None = None

    def start(
        self,
        stage: str,
        markdown: str,
        build_target: Callable[..., TargetInputs | None] | None = None,
    ) -> str:
        """Start through ``stage`` and return the id; reject a second active run."""
        run_id = generate_run_id(datetime.now(UTC), secrets.token_hex(RUN_ID_TOKEN_BYTES))
        cancel = threading.Event()
        with self._lock:
            if self._active_id is not None:
                raise RunInProgressError
            self._write_queued_status(run_id)
            self._active_id = run_id
            self._cancel = cancel
        request = RunRequest(document=DocumentInput(doc_id="debug", version="1", markdown=markdown))
        selected_stages = (
            None if stage == _ALL else frozenset(STAGE_NAMES[: STAGE_NAMES.index(stage) + 1])
        )
        thread = threading.Thread(
            target=self._work,
            args=(request, run_id, selected_stages, build_target, cancel),
            name=f"bast-debug-{run_id}",
            daemon=True,
        )
        thread.start()
        return run_id

    def stop(self, run_id: str) -> str:
        """Ask the active run to stop; return ``stopping``, ``aborted`` or ``not_running``."""
        with self._lock:
            if self._active_id == run_id and self._cancel is not None:
                self._cancel.set()
                return "stopping"
        return self._abort_orphan(run_id)

    def _abort_orphan(self, run_id: str) -> str:
        path = self._store.path_for(run_id, _STATUS_FILE)
        status = read_status(path)
        if status.get("state") not in {"RUNNING", "QUEUED"}:
            return "not_running"
        status["state"] = "ABORTED"
        status["finished_at"] = datetime.now(UTC).isoformat()
        status["error_code"] = "CONSOLE_RESTARTED"
        self._store.write_json(run_id, _STATUS_FILE, status)
        return "aborted"

    def _record_startup_failure(self, run_id: str, exc: Exception) -> None:
        """Write an ERROR status and trace entry when setup fails before the pipeline starts."""
        status_path = self._store.path_for(run_id, _STATUS_FILE)
        if (
            status_path.exists()
            and read_status(status_path).get("state") not in _INTERRUPTED_STATES
        ):
            return
        now = datetime.now(UTC).isoformat()
        error_code = type(exc).__name__
        status: dict[str, Any] = {
            "run_id": run_id,
            "state": "ERROR",
            "stage": None,
            "started_at": now,
            "finished_at": now,
            "stage_outcomes": {},
            "error_code": error_code,
        }
        self._store.write_json(run_id, _STATUS_FILE, status)
        event = {
            "ts": now,
            "run_id": run_id,
            "event": "run.startup_error",
            "stage": None,
            "data": {"error_type": error_code, "message": _scrub_error(str(exc)[:300])},
        }
        self._store.write_text(run_id, _TRACE_FILE, json.dumps(event, ensure_ascii=False) + "\n")

    def _write_queued_status(self, run_id: str) -> None:
        """Create the run folder before its background setup begins, for immediate console reads."""
        status: dict[str, Any] = {
            "run_id": run_id,
            "state": "QUEUED",
            "stage": None,
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "stage_outcomes": {},
            "error_code": None,
        }
        self._store.write_json(run_id, _STATUS_FILE, status)

    def _work(  # noqa: PLR0917 - one thread's inputs, all needed
        self,
        request: RunRequest,
        run_id: str,
        selected_stages: frozenset[str] | None,
        build_target: Callable[..., TargetInputs | None] | None,
        cancel: threading.Event,
    ) -> None:
        inputs: TargetInputs | None = None
        try:
            inputs = _invoke_target_builder(build_target, cancel)
            self._factory(inputs).run(
                request,
                run_id=run_id,
                only_stages=selected_stages,
                is_cancelled=cancel.is_set,
            )
        except Exception as exc:  # noqa: BLE001 - surface any setup failure in the run folder
            self._record_startup_failure(run_id, exc)
        finally:
            _close_target_inputs(inputs)
            with self._lock:
                self._active_id = None
                self._cancel = None


def _invoke_target_builder(
    build_target: Callable[..., TargetInputs | None] | None,
    cancel: threading.Event,
) -> TargetInputs | None:
    if build_target is None:
        return None
    if inspect.signature(build_target).parameters:
        return build_target(cancel)
    return build_target()


def _close_target_inputs(inputs: TargetInputs | None) -> None:
    if inputs is None:
        return
    close = getattr(inputs.probe, "close", None)
    if callable(close):
        with contextlib.suppress(OSError):
            close()


def _scrub_error(message: str) -> str:
    extra: list[str] = []
    with contextlib.suppress(OSError, ValueError):
        extra = Settings().secret_values()
    return str(redact(message, extra))


def _default_runner_factory(
    target: TargetInputs | None = None, *, runs_root: Path | None = None
) -> StageRunner:
    settings = Settings() if runs_root is None else Settings(runs_root=runs_root)
    return build_runner(build_runtime(settings), target=target)


def read_status(path: Path) -> dict[str, Any]:
    """Read a run status or return an empty mapping when it is unavailable."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def recover_interrupted_runs(runs_root: Path) -> None:
    """Mark runs left queued or running by a previous console process as aborted."""
    if not runs_root.is_dir():
        return
    for run_dir in runs_root.iterdir():
        if not run_dir.is_dir():
            continue
        status_path = console_path(run_dir, _STATUS_FILE)
        status = read_status(status_path)
        if status.get("state") not in _INTERRUPTED_STATES:
            continue
        status["state"] = "ABORTED"
        status["finished_at"] = datetime.now(UTC).isoformat()
        status["error_code"] = "CONSOLE_RESTARTED"
        status_path.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
