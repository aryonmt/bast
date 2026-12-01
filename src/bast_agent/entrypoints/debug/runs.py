"""Runs of the debug console: one background run at a time, on a stage or the whole pipeline."""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.entrypoints.bootstrap import build_runner, build_runtime
from bast_agent.entrypoints.settings import Settings
from bast_agent.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id
from bast_agent.modules.default_stages import TargetInputs

if TYPE_CHECKING:
    from pathlib import Path

    from bast_agent.domain.run import RunStatus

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
        only_stage: str | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RunStatus:
        """Run the whole pipeline, or only ``only_stage``, and return the final status."""
        ...


RunnerFactory = Callable[[TargetInputs | None], StageRunner]


class RunInProgressError(Exception):
    """Raised when a stage run is requested while another one is still active."""


class _RunStarter:
    """Runs one stage (or all) in a new run folder on a background thread; one at a time.

    The active run can be stopped by id. A run folder that still says RUNNING but has no
    thread (the console was restarted) is marked ABORTED when someone asks to stop it.
    """

    def __init__(self, runs_root: Path, factory: RunnerFactory) -> None:
        self._runs_root = runs_root
        self._factory = factory
        self._lock = threading.Lock()
        self._active_id: str | None = None
        self._cancel: threading.Event | None = None

    def start(
        self,
        stage: str,
        markdown: str,
        build_target: Callable[[], TargetInputs | None] | None = None,
    ) -> str:
        """Start the run and return its id; raise ``RunInProgressError`` if one is active."""
        run_id = generate_run_id(datetime.now(UTC), secrets.token_hex(RUN_ID_TOKEN_BYTES))
        cancel = threading.Event()
        with self._lock:
            if self._active_id is not None:
                raise RunInProgressError
            self._write_queued_status(run_id)
            self._active_id = run_id
            self._cancel = cancel
        request = RunRequest(document=DocumentInput(doc_id="debug", version="1", markdown=markdown))
        only = None if stage == _ALL else stage
        thread = threading.Thread(
            target=self._work,
            args=(request, run_id, only, build_target, cancel),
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
        path = self._runs_root / run_id / _STATUS_FILE
        status = _read_status(path)
        if status.get("state") not in {"RUNNING", "QUEUED"}:
            return "not_running"
        status["state"] = "ABORTED"
        status["finished_at"] = datetime.now(UTC).isoformat()
        status["error_code"] = "CONSOLE_RESTARTED"
        path.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
        return "aborted"

    def _record_startup_failure(self, run_id: str, exc: Exception) -> None:
        """Write an ERROR status and trace entry when setup fails before the pipeline starts."""
        run_dir = self._runs_root / run_id
        status_path = run_dir / _STATUS_FILE
        if status_path.exists() and _read_status(status_path).get("state") != "QUEUED":
            return
        run_dir.mkdir(parents=True, exist_ok=True)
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
        status_path.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        event = {
            "ts": now,
            "run_id": run_id,
            "event": "run.startup_error",
            "stage": None,
            "data": {"error_type": error_code, "message": str(exc)[:300]},
        }
        (run_dir / _TRACE_FILE).write_text(
            json.dumps(event, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def _write_queued_status(self, run_id: str) -> None:
        """Create the run folder before its background setup begins, for immediate console reads."""
        run_dir = self._runs_root / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        status: dict[str, Any] = {
            "run_id": run_id,
            "state": "QUEUED",
            "stage": None,
            "started_at": datetime.now(UTC).isoformat(),
            "finished_at": None,
            "stage_outcomes": {},
            "error_code": None,
        }
        (run_dir / _STATUS_FILE).write_text(
            json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _work(  # noqa: PLR0917 - one thread's inputs, all needed
        self,
        request: RunRequest,
        run_id: str,
        only: str | None,
        build_target: Callable[[], TargetInputs | None] | None,
        cancel: threading.Event,
    ) -> None:
        try:
            inputs = build_target() if build_target is not None else None
            self._factory(inputs).run(
                request, run_id=run_id, only_stage=only, is_cancelled=cancel.is_set
            )
        except Exception as exc:  # noqa: BLE001 - surface any setup failure in the run folder
            self._record_startup_failure(run_id, exc)
        finally:
            with self._lock:
                self._active_id = None
                self._cancel = None


def _default_runner_factory(target: TargetInputs | None = None) -> StageRunner:
    return build_runner(build_runtime(Settings()), target=target)


def _read_status(path: Path) -> dict[str, Any]:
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
        status_path = run_dir / _STATUS_FILE
        status = _read_status(status_path)
        if status.get("state") not in _INTERRUPTED_STATES:
            continue
        status["state"] = "ABORTED"
        status["finished_at"] = datetime.now(UTC).isoformat()
        status["error_code"] = "CONSOLE_RESTARTED"
        status_path.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
