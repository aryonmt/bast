"""Runs of the debug console: one background run at a time, on a stage or the whole pipeline."""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.entrypoints.bootstrap import build_runner, build_runtime
from bast_agent.entrypoints.settings import Settings
from bast_agent.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id
from bast_agent.modules.default_stages import TargetInputs

if TYPE_CHECKING:
    from pathlib import Path

    from bast_agent.domain.run import RunStatus

_ALL = "all"


class StageRunner(Protocol):
    """What the console needs from the pipeline (``PipelineRunner`` satisfies it)."""

    def run(
        self, request: RunRequest, *, run_id: str | None = None, only_stage: str | None = None
    ) -> RunStatus:
        """Run the whole pipeline, or only ``only_stage``, and return the final status."""
        ...


RunnerFactory = Callable[[TargetInputs | None], StageRunner]


class RunInProgressError(Exception):
    """Raised when a stage run is requested while another one is still active."""


class _RunStarter:
    """Runs one stage (or all) in a new run folder on a background thread; one at a time."""

    def __init__(self, runs_root: Path, factory: RunnerFactory) -> None:
        self._runs_root = runs_root
        self._factory = factory
        self._lock = threading.Lock()
        self._active = False

    def start(
        self,
        stage: str,
        markdown: str,
        build_target: Callable[[], TargetInputs | None] | None = None,
    ) -> str:
        """Start the run and return its id; raise ``RunInProgressError`` if one is active."""
        with self._lock:
            if self._active:
                raise RunInProgressError
            self._active = True
        request = RunRequest(document=DocumentInput(doc_id="debug", version="1", markdown=markdown))
        only = None if stage == _ALL else stage
        run_id = generate_run_id(datetime.now(UTC), secrets.token_hex(RUN_ID_TOKEN_BYTES))
        thread = threading.Thread(
            target=self._work,
            args=(request, run_id, only, build_target),
            name=f"bast-debug-{run_id}",
            daemon=True,
        )
        thread.start()
        return run_id

    def _work(
        self,
        request: RunRequest,
        run_id: str,
        only: str | None,
        build_target: Callable[[], TargetInputs | None] | None,
    ) -> None:
        try:
            inputs = build_target() if build_target is not None else None
            self._factory(inputs).run(request, run_id=run_id, only_stage=only)
        finally:
            with self._lock:
                self._active = False


def _default_runner_factory(target: TargetInputs | None = None) -> StageRunner:
    return build_runner(build_runtime(Settings()), target=target)
